"""Local multi-user authentication for hosted COVER mode (P4-05).

Separate SQLite auth store (users + hashed session tokens); default password
hashing is PBKDF2-HMAC-SHA256 with per-user salt and constant-time comparison.
Sessions are random opaque tokens stored only as SHA-256 hashes with expiry.
Each authenticated user gets an isolated SQLite database via the web layer.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .util import harden_private_dir, harden_private_file, new_id, utcnow

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]+$")
PBKDF2_ITERATIONS = 600_000
SESSION_TTL_SECONDS = 7 * 24 * 3600
# Constant-time-ish dummy hash used for unknown emails so login timing cannot
# cheaply distinguish "no such account" from "wrong password".
_DUMMY_PASSWORD_HASH = (
    "pbkdf2_sha256$600000$00000000000000000000000000000000$"
    "905fbdce544559428acba47884c0dd9e55a9e4a4d634ffe935a51be5253672c6"
)


class AttemptThrottle:
    """Small in-memory failure throttle (per-process) for login/registration abuse."""

    def __init__(self, max_attempts: int = 10, window_seconds: int = 300, max_keys: int = 5000) -> None:
        self.max_attempts = max(1, int(max_attempts))
        self.window_seconds = max(1, int(window_seconds))
        self.max_keys = max(10, int(max_keys))
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _prune_locked(self, now: float) -> None:
        cutoff = now - self.window_seconds
        stale = [k for k, ts in self._failures.items() if not ts or ts[-1] <= cutoff]
        for k in stale:
            self._failures.pop(k, None)
        while len(self._failures) > self.max_keys:
            # Drop the oldest bucket to bound memory under random-key floods.
            oldest = min(self._failures, key=lambda k: self._failures[k][0] if self._failures[k] else 0.0)
            self._failures.pop(oldest, None)

    def retry_after(self, key: str, now: float | None = None) -> int:
        now = time.time() if now is None else float(now)
        with self._lock:
            self._prune_locked(now)
            ts = [t for t in self._failures.get(key, []) if t > now - self.window_seconds]
            if ts:
                self._failures[key] = ts
            if len(ts) >= self.max_attempts:
                return max(1, int(self.window_seconds - (now - ts[0])))
            return 0

    def record_failure(self, key: str, now: float | None = None) -> None:
        now = time.time() if now is None else float(now)
        with self._lock:
            self._prune_locked(now)
            ts = [t for t in self._failures.get(key, []) if t > now - self.window_seconds]
            ts.append(now)
            self._failures[key] = ts

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


class AuthError(ValueError):
    pass


def hash_password(password: str, *, iterations: int = PBKDF2_ITERATIONS) -> str:
    if not isinstance(password, str) or len(password) < 8:
        raise AuthError("password must be at least 8 characters")
    if len(password) > 256:
        raise AuthError("password too long")
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        if len(str(password)) > 256:
            return False
        algo, iters_s, salt, expected = str(stored).split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", str(password).encode("utf-8"), bytes.fromhex(salt), int(iters_s))
        return hmac.compare_digest(dk.hex(), expected)
    except Exception:  # noqa: BLE001
        return False


def normalize_email(email: str) -> str:
    return str(email or "").strip().lower()


def hosted_user_dir(users_dir: str, user_id: str) -> Path:
    """Return the isolated private data directory for a hosted account."""
    uid = str(user_id or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", uid):
        raise AuthError("invalid user id")
    return Path(harden_private_dir(Path(users_dir) / uid))


def hosted_user_db_path(users_dir: str, user_id: str) -> Path:
    """Each hosted account keeps its DB and documents archive in its own directory."""
    return hosted_user_dir(users_dir, user_id) / "cover.db"


class AuthStore:
    def __init__(self, path: str = "cover_auth.db"):
        self.path = str(path)
        if self.path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self.conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA busy_timeout = 5000")
        self.conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            harden_private_file(self.path)
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                expires_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
            """
        )

    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def create_user(self, email: str, password: str) -> dict[str, Any]:
        em = normalize_email(email)
        if len(em) > 254 or any(ord(ch) < 32 for ch in em) or not EMAIL_RE.match(em):
            raise AuthError("valid email is required")
        ph = hash_password(password)
        uid = new_id("usr")
        try:
            self.conn.execute("INSERT INTO users(id, email, password_hash, created_at) VALUES (?,?,?,?)", (uid, em, ph, utcnow()))
        except sqlite3.IntegrityError as exc:
            raise AuthError("an account with that email already exists") from exc
        return {"id": uid, "email": em, "created_at": utcnow()}

    def authenticate(self, email: str, password: str) -> dict[str, Any] | None:
        em = normalize_email(email)
        if len(em) > 254 or any(ord(ch) < 32 for ch in em):
            verify_password(password or "", _DUMMY_PASSWORD_HASH)
            return None
        row = self.conn.execute("SELECT * FROM users WHERE email=?", (em,)).fetchone()
        if row is None:
            # Fixed dummy verification avoids obvious timing-based user enumeration.
            verify_password(password or "", _DUMMY_PASSWORD_HASH)
            return None
        if not verify_password(password or "", row["password_hash"]):
            return None
        return {"id": row["id"], "email": row["email"], "created_at": row["created_at"]}

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT id, email, created_at FROM users WHERE id=?", (user_id,)).fetchone()
        return dict(row) if row is not None else None

    def list_users(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute("SELECT id, email, created_at FROM users ORDER BY created_at, email")]

    def delete_user(self, user_id: str) -> bool:
        cur = self.conn.execute("DELETE FROM users WHERE id=?", (user_id,))
        return cur.rowcount > 0

    def set_password(self, email: str, new_password: str) -> bool:
        ph = hash_password(new_password)
        cur = self.conn.execute("UPDATE users SET password_hash=? WHERE email=?", (ph, normalize_email(email)))
        if cur.rowcount:
            # invalidate existing sessions for that user
            row = self.conn.execute("SELECT id FROM users WHERE email=?", (normalize_email(email),)).fetchone()
            if row is not None:
                self.conn.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
        return cur.rowcount > 0

    def create_session(self, user_id: str, *, ttl_seconds: int = SESSION_TTL_SECONDS) -> str:
        token = secrets.token_urlsafe(32)
        th = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = int(time.time())
        self.conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        self.conn.execute(
            "INSERT INTO sessions(token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
            (th, user_id, utcnow(), now + int(ttl_seconds)),
        )
        return token

    def get_session(self, token: str | None) -> dict[str, Any] | None:
        if not token:
            return None
        th = hashlib.sha256(token.encode("utf-8")).hexdigest()
        row = self.conn.execute("SELECT * FROM sessions WHERE token_hash=?", (th,)).fetchone()
        if row is None:
            return None
        if int(row["expires_at"]) <= int(time.time()):
            self.conn.execute("DELETE FROM sessions WHERE token_hash=?", (th,))
            return None
        user = self.get_user(row["user_id"])
        return {**user, "session_token_hash": th} if user else None

    def delete_session(self, token: str | None) -> None:
        if not token:
            return
        th = hashlib.sha256(token.encode("utf-8")).hexdigest()
        self.conn.execute("DELETE FROM sessions WHERE token_hash=?", (th,))

    def delete_user_sessions(self, user_id: str) -> None:
        self.conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
