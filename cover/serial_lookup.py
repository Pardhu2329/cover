"""Best-effort serial/IMEI validation and manufacturer lookup adapters.

Honesty rules:
  * Offline checksum/format validation never claims ownership or model identity.
  * External lookup providers are optional and configured by environment variables
    (URL + token name). Provider errors/absence become ``unavailable`` results,
    never invented model/brand/serial facts.
  * A lookup result is recorded as an audit event on the line item and surfaced
    for human review when invalid/mismatched/unavailable.
"""
from __future__ import annotations

import os
import re
from typing import Any, Callable
from urllib.parse import urlsplit

from .orders import attach_serial
from .store import Store
from .util import is_loopback_host, utcnow

SERIAL_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-]{3,63}$")


def luhn_valid(number: str) -> bool:
    """Return True when a digit string passes the Luhn check."""
    digits = [int(ch) for ch in number if ch.isdigit()]
    if not digits or len(digits) != len(number):
        return False
    total = 0
    parity = len(digits) % 2
    for i, d in enumerate(digits):
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def normalize_serial(serial: str) -> str:
    return re.sub(r"\s+", "", str(serial or "").strip())


def validate_serial(serial: str) -> dict[str, Any]:
    """Offline format/checksum validation only; never claims model/ownership."""
    norm = normalize_serial(serial)
    if not norm:
        return {"serial": "", "format": "unknown", "status": "invalid", "reason": "serial is empty", "checksum_valid": None}
    if norm.isdigit() and len(norm) in (14, 15):
        ok = len(norm) == 15 and luhn_valid(norm)
        return {
            "serial": norm,
            "format": "imei" if len(norm) == 15 else "imei14",
            "status": "format_valid" if ok else "invalid",
            "checksum_valid": ok,
            "reason": None if ok else ("IMEI must be 15 digits and pass Luhn check" if len(norm) == 14 else "IMEI checksum (Luhn) failed"),
        }
    if norm.isdigit():
        return {
            "serial": norm,
            "format": "numeric",
            "status": "invalid",
            "checksum_valid": None,
            "reason": "numeric serial must be a 15-digit IMEI (14-digit IMEI without check digit is not verified)",
        }
    if any(ch.isalpha() for ch in norm) and SERIAL_RE.match(norm.upper()):
        return {
            "serial": norm.upper(),
            "format": "serial",
            "status": "format_valid",
            "checksum_valid": None,
            "reason": None,
            "note": "Generic serial format validated; no checksum/ownership check available.",
        }
    return {
        "serial": norm,
        "format": "unknown",
        "status": "invalid",
        "reason": "unrecognised serial format (expected 15-digit IMEI or 4-64 alphanumeric characters)",
        "checksum_valid": None,
    }


def _http_post_default(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int) -> Any:
    import requests

    return requests.post(url, json=payload, headers=headers, timeout=timeout, allow_redirects=False)


def _safe_lookup_url(url: str) -> bool:
    try:
        parsed = urlsplit(str(url or "").strip())
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    return parsed.scheme == "https" or is_loopback_host(parsed.hostname)


class ChecksumLookupAdapter:
    """Offline adapter: format/IMEI Luhn validation only. Never claims ownership/model."""

    name = "checksum"

    def lookup(self, serial: str, *, model: str | None = None) -> dict[str, Any]:
        v = validate_serial(serial)
        return {
            "provider": self.name,
            "serial": v["serial"],
            "format": v["format"],
            "status": v["status"],
            "checksum_valid": v.get("checksum_valid"),
            "model": None,
            "reason": v.get("reason"),
            "note": v.get("note") or "Offline checksum/format validation only; no manufacturer/ownership lookup performed.",
            "checked_at": utcnow(),
        }


class HttpLookupAdapter:
    """Optional generic JSON lookup adapter.

    Configure ``COVER_SERIAL_LOOKUP_URL`` (and optionally ``COVER_SERIAL_LOOKUP_TOKEN_ENV``
    naming an env var holding a bearer token). Expected response JSON:
    ``{"found": true, "serial": "...", "model": "...", "brand": "..."}``.
    Anything else/errors become ``unavailable`` or ``not_found`` — never invented.
    """

    name = "http"

    def __init__(
        self,
        url: str | None = None,
        token: str | None = None,
        *,
        timeout: int = 10,
        post: Callable[..., Any] | None = None,
    ) -> None:
        self.url = url
        self.token = token
        self.timeout = timeout
        self._post = post

    def lookup(self, serial: str, *, model: str | None = None) -> dict[str, Any]:
        base = {"provider": self.name, "serial": normalize_serial(serial), "model": None, "checked_at": utcnow()}
        if not self.url:
            return {**base, "status": "unavailable", "reason": "serial lookup URL not configured (set COVER_SERIAL_LOOKUP_URL)"}
        if not _safe_lookup_url(self.url):
            return {**base, "status": "unavailable", "reason": "serial lookup URL must use HTTPS unless it is a loopback/local endpoint"}
        payload = {"serial": base["serial"], "model": model}
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        post = self._post or _http_post_default
        try:
            resp = post(self.url, payload, headers, self.timeout)
        except Exception as exc:  # noqa: BLE001
            return {**base, "status": "unavailable", "reason": f"lookup request failed: {type(exc).__name__}"}
        if getattr(resp, "status_code", 0) != 200:
            return {**base, "status": "unavailable", "reason": f"lookup provider returned HTTP {getattr(resp, 'status_code', '?')}"}
        try:
            data = resp.json()
        except Exception:  # noqa: BLE001
            return {**base, "status": "unavailable", "reason": "lookup provider returned invalid JSON"}
        if not isinstance(data, dict):
            return {**base, "status": "unavailable", "reason": "lookup provider returned invalid payload"}
        if not data.get("found"):
            return {**base, "status": "not_found", "reason": "provider has no record for this serial"}
        provider_model = str(data.get("model") or "").strip() or None
        provider_serial = str(data.get("serial") or "").strip()
        out = {
            **base,
            "status": "verified",
            "model": provider_model,
            "brand": str(data.get("brand") or "").strip() or None,
            "provider_serial": provider_serial or None,
        }
        if provider_serial and normalize_serial(provider_serial).upper() != base["serial"].upper():
            return {**out, "status": "mismatch", "reason": "provider returned a different serial"}
        if model and provider_model and model.strip().lower() not in provider_model.lower() and provider_model.lower() not in model.strip().lower():
            return {**out, "status": "mismatch", "reason": "provider model does not match product model"}
        return out


def get_adapter(provider: str = "checksum", *, env: dict[str, str] | None = None, post: Callable[..., Any] | None = None) -> Any:
    env = env if env is not None else os.environ
    if provider == "checksum":
        return ChecksumLookupAdapter()
    if provider == "http":
        token_env = env.get("COVER_SERIAL_LOOKUP_TOKEN_ENV") or "COVER_SERIAL_LOOKUP_TOKEN"
        return HttpLookupAdapter(env.get("COVER_SERIAL_LOOKUP_URL"), env.get(token_env), post=post)
    raise ValueError(f"unknown serial lookup provider: {provider}")


def lookup_serial(serial: str, *, provider: str = "checksum", model: str | None = None, env: dict[str, str] | None = None, post: Callable[..., Any] | None = None) -> dict[str, Any]:
    return get_adapter(provider, env=env, post=post).lookup(serial, model=model)


def verify_line_item_serial(
    store: Store,
    line_item_id: str,
    serial: str,
    *,
    provider: str = "checksum",
    model: str | None = None,
    env: dict[str, str] | None = None,
    post: Callable[..., Any] | None = None,
    actor: str = "cli",
) -> dict[str, Any]:
    """Attach serial to a line item, record lookup result/audit/review honestly."""
    li = attach_serial(store, line_item_id, serial, method=f"lookup:{provider}", actor=actor)
    result = lookup_serial(serial, provider=provider, model=model, env=env, post=post)
    store.audit(actor, "line_item.serial.lookup", "line_item", line_item_id, result)
    if result["status"] in ("invalid", "mismatch", "unavailable"):
        result["review_item_id"] = store.add_review(
            "serial",
            "serial_verification_failed",
            "line_item",
            line_item_id,
            payload=result,
        )
    return {"line_item": li, "lookup": result}
