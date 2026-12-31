"""Gmail API OAuth + read-only message ingestion (P4-03).

Uses stdlib + requests only. OAuth is installed-app loopback flow:
  1. ``cover gmail-auth --client-id ... --client-secret ...`` opens consent URL,
     receives the code on ``http://127.0.0.1:<port>/`` and exchanges it for tokens.
  2. Refresh token is stored locally in ``gmail_token.json`` (gitignored; override
     with ``--token-file`` / ``COVER_GMAIL_TOKEN_FILE``). Client id/secret come from
     env or flags and are not needed in the token file.
  3. ``cover ingest-gmail --query "..." --limit N`` refreshes an access token and
     downloads raw RFC822 messages via Gmail REST ``format=raw``, then feeds them
     through the same dedupe/clustering/extraction pipeline as .eml files.

Read-only scope: https://www.googleapis.com/auth/gmail.readonly. No send/modify.
Errors never include tokens/client secrets.
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any, Callable

from ..util import harden_private_file

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
DEFAULT_TOKEN_FILE = "gmail_token.json"


class GmailAPIError(ValueError):
    pass


@dataclass
class GmailTokens:
    refresh_token: str | None = None
    access_token: str | None = None
    expires_at: float | None = None


def default_token_file() -> str:
    return os.environ.get("COVER_GMAIL_TOKEN_FILE") or DEFAULT_TOKEN_FILE


def load_token_file(path: str | None = None) -> dict[str, Any]:
    p = Path(path or default_token_file())
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:  # noqa: BLE001
        raise GmailAPIError(f"could not read Gmail token file: {type(exc).__name__}") from exc


def save_token_file(data: dict[str, Any], path: str | None = None) -> str:
    """Atomically write OAuth tokens with owner-only permissions (best effort POSIX)."""
    p = Path(path or default_token_file())
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{secrets.token_hex(8)}.tmp")
    payload = json.dumps(data, indent=2, sort_keys=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, p)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    harden_private_file(p)
    return str(p)


def build_auth_url(client_id: str, redirect_uri: str, state: str, *, scope: str = GMAIL_READONLY_SCOPE) -> str:
    if not client_id:
        raise GmailAPIError("client_id is required")
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": scope,
        "access_type": "offline",
        "include_granted_scopes": "true",
        "prompt": "consent",
        "state": state,
    }
    return AUTH_ENDPOINT + "?" + urllib.parse.urlencode(params)


def _default_post(url: str, data: dict[str, Any] | None = None, headers: dict[str, str] | None = None, timeout: int = 20) -> Any:
    import requests

    return requests.post(url, data=data, headers=headers, timeout=timeout, allow_redirects=False)


def _default_get(url: str, headers: dict[str, str] | None = None, params: dict[str, Any] | None = None, timeout: int = 20) -> Any:
    import requests

    return requests.get(url, headers=headers, params=params, timeout=timeout, allow_redirects=False)


def exchange_code_for_tokens(
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    *,
    post: Callable[..., Any] | None = None,
    timeout: int = 20,
) -> dict[str, Any]:
    if not code or not client_id or not client_secret:
        raise GmailAPIError("code, client_id and client_secret are required")
    post_fn = post or _default_post
    try:
        resp = post_fn(
            TOKEN_ENDPOINT,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=timeout,
        )
    except Exception as exc:  # noqa: BLE001
        raise GmailAPIError(f"Gmail token exchange failed: {type(exc).__name__}") from exc
    if getattr(resp, "status_code", 0) != 200:
        raise GmailAPIError(f"Gmail token exchange failed: HTTP {getattr(resp, 'status_code', '?')}")
    try:
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise GmailAPIError("Gmail token endpoint returned invalid JSON") from exc
    if not isinstance(data, dict) or not data.get("access_token"):
        raise GmailAPIError("Gmail token response missing access_token")
    if not data.get("refresh_token"):
        # Offline access needs prompt=consent; without refresh token the flow is incomplete.
        raise GmailAPIError("Gmail token response missing refresh_token (revoke app access and retry with consent)")
    expires_in = int(data.get("expires_in") or 3600)
    return {
        "refresh_token": data["refresh_token"],
        "access_token": data["access_token"],
        "expires_at": time.time() + expires_in,
        "scope": data.get("scope"),
        "token_type": data.get("token_type") or "Bearer",
    }


def run_oauth_loopback(
    client_id: str,
    client_secret: str,
    *,
    port: int = 8767,
    token_file: str | None = None,
    open_browser: bool = True,
    timeout_seconds: int = 180,
    post: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Run installed-app OAuth loopback flow and store refresh/access tokens locally."""
    redirect_uri = f"http://127.0.0.1:{port}/"
    state = secrets.token_urlsafe(24)
    result: dict[str, Any] = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:  # noqa: N802
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if qs.get("state", [""])[0] != state:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"state mismatch")
                return
            if "error" in qs:
                result["error"] = qs["error"][0]
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"OAuth error; you can close this tab.")
                return
            code = (qs.get("code") or [""])[0]
            result["code"] = code
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<html><body><h3>COVER Gmail authorization received.</h3><p>You can close this tab and return to the terminal.</p></body></html>")

    srv = HTTPServer(("127.0.0.1", port), Handler)
    url = build_auth_url(client_id, redirect_uri, state)
    thread = Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        if open_browser:
            try:
                webbrowser.open(url)
            except Exception:  # noqa: BLE001
                pass
        deadline = time.time() + max(5, timeout_seconds)
        while time.time() < deadline and not result:
            time.sleep(0.1)
    finally:
        srv.shutdown()
        srv.server_close()
    if result.get("error"):
        raise GmailAPIError(f"OAuth denied/error: {result['error']}")
    if not result.get("code"):
        raise GmailAPIError("OAuth timed out waiting for authorization code")
    tokens = exchange_code_for_tokens(result["code"], client_id, client_secret, redirect_uri, post=post)
    path = save_token_file(tokens, token_file)
    return {"token_file": path, "scope": tokens.get("scope"), "has_refresh_token": True, "auth_url": url}


class GmailAPIClient:
    """Minimal read-only Gmail REST client with refresh-token OAuth."""

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        refresh_token: str | None = None,
        access_token: str | None = None,
        *,
        token_file: str | None = None,
        timeout: int = 20,
        post: Callable[..., Any] | None = None,
        get: Callable[..., Any] | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        env = env if env is not None else os.environ
        tf = load_token_file(token_file) if (token_file or os.environ.get("COVER_GMAIL_TOKEN_FILE") or Path(default_token_file()).is_file()) else {}
        self.client_id = (client_id or env.get("COVER_GMAIL_CLIENT_ID") or "").strip()
        self.client_secret = (client_secret or env.get("COVER_GMAIL_CLIENT_SECRET") or "").strip()
        self.refresh_token = (refresh_token or env.get("COVER_GMAIL_REFRESH_TOKEN") or tf.get("refresh_token") or "").strip()
        self.access_token = (access_token or env.get("COVER_GMAIL_ACCESS_TOKEN") or tf.get("access_token") or "").strip()
        self.token_expires_at = float(tf.get("expires_at") or 0) if tf.get("access_token") == self.access_token else 0.0
        self.timeout = timeout
        self._post = post
        self._get = get

    def _ensure_access_token(self) -> str:
        if self.access_token and (self.token_expires_at == 0 or self.token_expires_at > time.time() + 30):
            return self.access_token
        if not self.refresh_token:
            raise GmailAPIError("Gmail credentials missing: set COVER_GMAIL_REFRESH_TOKEN or run `cover gmail-auth` (and client id/secret env vars)")
        if not self.client_id or not self.client_secret:
            raise GmailAPIError("Gmail refresh requires COVER_GMAIL_CLIENT_ID and COVER_GMAIL_CLIENT_SECRET")
        post_fn = self._post or _default_post
        try:
            resp = post_fn(
                TOKEN_ENDPOINT,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "refresh_token": self.refresh_token,
                    "grant_type": "refresh_token",
                },
                timeout=self.timeout,
            )
        except Exception as exc:  # noqa: BLE001
            raise GmailAPIError(f"Gmail token refresh failed: {type(exc).__name__}") from exc
        if getattr(resp, "status_code", 0) != 200:
            raise GmailAPIError(f"Gmail token refresh failed: HTTP {getattr(resp, 'status_code', '?')}")
        try:
            data = resp.json()
        except Exception as exc:  # noqa: BLE001
            raise GmailAPIError("Gmail token endpoint returned invalid JSON") from exc
        token = (data or {}).get("access_token") if isinstance(data, dict) else None
        if not token:
            raise GmailAPIError("Gmail token refresh response missing access_token")
        self.access_token = token
        self.token_expires_at = time.time() + int((data or {}).get("expires_in") or 3600)
        return token

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._ensure_access_token()}", "Accept": "application/json"}

    def list_message_ids(self, query: str = "", *, limit: int = 10) -> list[str]:
        get_fn = self._get or _default_get
        params: dict[str, Any] = {"maxResults": max(1, min(int(limit), 500))}
        if query:
            params["q"] = query
        try:
            resp = get_fn(f"{GMAIL_API_BASE}/messages", headers=self._headers(), params=params, timeout=self.timeout)
        except GmailAPIError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise GmailAPIError(f"Gmail list request failed: {type(exc).__name__}") from exc
        if getattr(resp, "status_code", 0) != 200:
            raise GmailAPIError(f"Gmail list failed: HTTP {getattr(resp, 'status_code', '?')}")
        try:
            data = resp.json()
        except Exception:  # noqa: BLE001
            raise GmailAPIError("Gmail list returned invalid JSON")
        msgs = data.get("messages") if isinstance(data, dict) else None
        if not isinstance(msgs, list):
            return []
        return [str(m["id"]) for m in msgs if isinstance(m, dict) and m.get("id")][:limit]

    def get_message_raw(self, message_id: str) -> bytes:
        get_fn = self._get or _default_get
        try:
            resp = get_fn(f"{GMAIL_API_BASE}/messages/{urllib.parse.quote(message_id)}", headers=self._headers(), params={"format": "raw"}, timeout=self.timeout)
        except GmailAPIError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise GmailAPIError(f"Gmail get request failed: {type(exc).__name__}") from exc
        if getattr(resp, "status_code", 0) != 200:
            raise GmailAPIError(f"Gmail get failed: HTTP {getattr(resp, 'status_code', '?')}")
        try:
            data = resp.json()
        except Exception:  # noqa: BLE001
            raise GmailAPIError("Gmail get returned invalid JSON")
        raw_b64 = data.get("raw") if isinstance(data, dict) else None
        if not raw_b64 or not isinstance(raw_b64, str):
            raise GmailAPIError("Gmail get response missing raw message")
        pad = "=" * (-len(raw_b64) % 4)
        try:
            return base64.urlsafe_b64decode(raw_b64 + pad)
        except Exception as exc:  # noqa: BLE001
            raise GmailAPIError(f"Gmail raw message decode failed: {type(exc).__name__}") from exc

    def fetch_messages(self, query: str = "", *, limit: int = 10) -> list[tuple[str, bytes]]:
        ids = self.list_message_ids(query, limit=limit)
        out: list[tuple[str, bytes]] = []
        for mid in ids:
            try:
                out.append((mid, self.get_message_raw(mid)))
            except GmailAPIError:
                raise
        return out


def ingest_gmail(
    store: Any,
    client: GmailAPIClient,
    *,
    query: str = "",
    limit: int = 10,
    actor: str = "gmail-api",
    as_of: Any = None,
    llm_fallback: bool = False,
) -> list[dict[str, Any]]:
    """Fetch raw Gmail API messages and ingest each via the .eml pipeline."""
    from .pipeline import ingest_eml_bytes

    results: list[dict[str, Any]] = []
    ids = client.list_message_ids(query, limit=limit)
    for mid in ids:
        label = f"gmail:{mid}"
        try:
            raw = client.get_message_raw(mid)
            res = ingest_eml_bytes(store, raw, filename=label, actor=actor, as_of=as_of, llm_fallback=llm_fallback)
            results.append(res)
        except Exception as exc:  # noqa: BLE001 - one bad message must not abort batch
            results.append({"filename": label, "status": "rejected", "error": f"{type(exc).__name__}: {exc}", "issues": [str(exc)], "review_item_ids": []})
    return results
