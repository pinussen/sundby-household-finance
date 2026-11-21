"""Local personal accounts and revocable sessions for one private household.

Passwords are stored only as salted scrypt hashes. Sessions are memory-only and
are invalidated on process restart or when a user's password hash changes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .config import ConfigurationError, Settings, _check_private_file, _private_path


class AuthError(ValueError):
    pass


@dataclass(frozen=True)
class WebSettings:
    auth_file: Path = field(repr=False)
    origin: str
    secure_cookie: bool
    host: str

    @classmethod
    def from_env(cls, settings: Settings, environ=None):
        env = os.environ if environ is None else environ
        try:
            path = _private_path(
                env.get("HOUSEHOLD_FINANCE_AUTH_FILE", str(settings.data_dir / "users.json")),
                settings.code_roots,
            )
            origin = env.get("HOUSEHOLD_FINANCE_PUBLIC_ORIGIN", "http://127.0.0.1:8000").rstrip("/")
            parsed = urlsplit(origin)
            parsed.port  # Validate a present port without retaining private values.
            if (
                parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username or parsed.password or parsed.path
                or parsed.query or parsed.fragment or "*" in parsed.hostname
                or (parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"})
            ):
                raise ConfigurationError("CONFIG_PUBLIC_ORIGIN_INVALID")
            return cls(path, origin, parsed.scheme == "https", parsed.hostname)
        except ConfigurationError:
            raise
        except (ValueError, OSError):
            raise ConfigurationError("CONFIG_WEB_INVALID") from None


def _derive(password: str, salt: str) -> str:
    return hashlib.scrypt(
        password.encode("utf-8"), salt=bytes.fromhex(salt), n=16384, r=8, p=1,
        dklen=32, maxmem=64 * 1024 * 1024,
    ).hex()


def _load_users(path: Path) -> dict:
    try:
        _check_private_file(path)
        if path.stat().st_size > 65536:
            raise ValueError()
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != 1 or not isinstance(data.get("users"), dict):
            raise ValueError()
        for name, entry in data["users"].items():
            if not isinstance(name, str) or not isinstance(entry, dict):
                raise ValueError()
            if not re.fullmatch(r"[0-9a-f]{32}", entry.get("salt", "")):
                raise ValueError()
            if not re.fullmatch(r"[0-9a-f]{64}", entry.get("hash", "")):
                raise ValueError()
        return data["users"]
    except (OSError, ValueError, TypeError, AttributeError):
        raise AuthError("AUTH_CONFIGURATION_UNAVAILABLE") from None


def set_password(settings: Settings, username: str, password: str, *, environ=None) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", username):
        raise AuthError("AUTH_USERNAME_INVALID")
    if not 12 <= len(password) <= 1024:
        raise AuthError("AUTH_PASSWORD_LENGTH")
    settings.prepare_runtime()
    config = WebSettings.from_env(settings, environ)
    path = config.auth_file
    users = _load_users(path) if path.exists() else {}
    salt = secrets.token_hex(16)
    users[username] = {"salt": salt, "hash": _derive(password, salt)}
    temp_name = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temp_name = file.name
            os.chmod(temp_name, 0o600)
            json.dump({"version": 1, "users": users}, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_name, path)
    except OSError:
        raise AuthError("AUTH_CONFIGURATION_WRITE_FAILED") from None
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


class Sessions:
    """Single-process session store. Production runs one application worker."""

    lifetime = 12 * 60 * 60

    def __init__(self, path: Path):
        if not _load_users(path):
            raise AuthError("AUTH_USERS_REQUIRED")
        self.path = path
        self._sessions = {}
        self._attempts = {}
        self._lock = threading.Lock()
        self._dummy_salt = secrets.token_hex(16)
        self._dummy_hash = _derive(secrets.token_urlsafe(24), self._dummy_salt)

    def login(self, username: str, password: str, peer: str) -> tuple[str, dict]:
        now = time.monotonic()
        with self._lock:
            self._attempts = {k: v for k, v in self._attempts.items() if now - v[1] < 60}
            count, _ = self._attempts.get(peer, (0, now))
            if count >= 10 or len(self._attempts) >= 4096:
                raise AuthError("AUTH_TRY_LATER")
            self._attempts[peer] = (count + 1, now)
        users = _load_users(self.path)
        entry = users.get(username)
        salt = entry["salt"] if entry else self._dummy_salt
        expected = entry["hash"] if entry else self._dummy_hash
        candidate = _derive(password if len(password) <= 1024 else "", salt)
        if not secrets.compare_digest(candidate, expected) or entry is None:
            raise AuthError("AUTH_INVALID_CREDENTIALS")
        token = secrets.token_urlsafe(32)
        session = {
            "username": username, "csrf": secrets.token_urlsafe(32),
            "expires": now + self.lifetime, "fingerprint": entry["hash"],
        }
        with self._lock:
            self._attempts.pop(peer, None)
            self._sessions = {k: v for k, v in self._sessions.items() if v["expires"] > now}
            if len(self._sessions) >= 1000:
                raise AuthError("AUTH_TRY_LATER")
            self._sessions[hashlib.sha256(token.encode()).hexdigest()] = session
        return token, session

    def get(self, token: str | None) -> dict:
        if token is None or len(token) > 128:
            raise AuthError("AUTH_REQUIRED")
        key = hashlib.sha256(token.encode()).hexdigest()
        with self._lock:
            session = self._sessions.get(key)
        users = _load_users(self.path)
        if (
            session is None or session["expires"] <= time.monotonic()
            or users.get(session["username"], {}).get("hash") != session["fingerprint"]
        ):
            with self._lock:
                self._sessions.pop(key, None)
            raise AuthError("AUTH_REQUIRED")
        return session

    def logout(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._sessions.pop(hashlib.sha256(token.encode()).hexdigest(), None)
