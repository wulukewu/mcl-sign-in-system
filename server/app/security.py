"""Password hashing, sessions and encryption of stored secrets."""

import hashlib
import json
import secrets
import time

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from cryptography.fernet import Fernet, InvalidToken

from .db import Database, now

SESSION_DAYS = 30
_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


class Vault:
    """Encrypts secrets at rest. The key lives in the environment, not in the data volume."""

    def __init__(self, key: str):
        try:
            self._fernet = Fernet(key.encode())
        except ValueError as exc:
            raise RuntimeError(
                "SECRET_KEY is missing or invalid. Generate one with: openssl rand -base64 32 | tr '+/' '-_'"
            ) from exc

    def seal(self, value) -> bytes:
        return self._fernet.encrypt(json.dumps(value).encode())

    def open(self, blob: bytes | None):
        if not blob:
            return None
        try:
            return json.loads(self._fernet.decrypt(blob))
        except InvalidToken as exc:
            raise ValueError("無法解密已儲存的資料，SECRET_KEY 可能換過，請重新填寫") from exc


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    try:
        # Unknown users still cost one hash, so timing does not reveal who exists.
        return _hasher.verify(stored or _DUMMY_HASH, password) and stored is not None
    except (Argon2Error, InvalidHashError):
        return False


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def session_tag(token: str) -> str:
    """分頁核對用的識別值，不是 Cookie，也不能用來登入。"""
    return _digest("panel:" + token)


def create_session(db: Database, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    db.run("DELETE FROM sessions WHERE expires_at < ?", now())
    db.run(
        "INSERT INTO sessions VALUES (?, ?, ?)", _digest(token), user_id, now() + SESSION_DAYS * 86400
    )
    return token


def session_user(db: Database, token: str | None) -> dict | None:
    if not token:
        return None
    return db.one(
        "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id"
        " WHERE s.token_hash = ? AND s.expires_at > ? AND u.disabled = 0",
        _digest(token),
        now(),
    )


def drop_session(db: Database, token: str | None) -> None:
    if token:
        db.run("DELETE FROM sessions WHERE token_hash = ?", _digest(token))


class Throttle:
    """Allows `limit` failures per key inside a sliding window."""

    def __init__(self, limit: int = 8, window: int = 600):
        self.limit, self.window = limit, window
        self._hits: dict[str, list[float]] = {}

    def blocked(self, key: str) -> bool:
        cutoff = time.monotonic() - self.window
        hits = [t for t in self._hits.get(key, []) if t > cutoff]
        if hits:
            self._hits[key] = hits
        else:
            self._hits.pop(key, None)
        return len(hits) >= self.limit

    def fail(self, key: str) -> None:
        self._hits.setdefault(key, []).append(time.monotonic())

    def clear(self, key: str) -> None:
        self._hits.pop(key, None)
