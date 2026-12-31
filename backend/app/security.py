import asyncio
import hashlib
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection

from .models import AuthSession, User, utcnow

COOKIE = "ds_portal_session"  # the old name, so that nobody is signed out
USERNAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,30}[a-z0-9]")
MIN_PASSWORD = 8

_hasher = PasswordHasher()
# Verified against when the user is unknown, so response time does not reveal who exists.
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


def valid_username(name: str) -> bool:
    return USERNAME_RE.fullmatch(name) is not None


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


def _verify(stored: str, password: str) -> bool:
    try:
        return _hasher.verify(stored, password)
    except (VerificationError, InvalidHashError):
        return False


async def verify_password(stored: str | None, password: str) -> bool:
    ok = await asyncio.to_thread(_verify, stored or _DUMMY_HASH, password)
    return ok and stored is not None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_session(db: AsyncSession, user: User, days: int) -> str:
    token = secrets.token_urlsafe(32)
    await db.execute(delete(AuthSession).where(AuthSession.expires_at < utcnow()))
    db.add(AuthSession(token_hash=hash_token(token), user_id=user.id, expires_at=utcnow() + timedelta(days=days)))
    await db.commit()
    return token


async def user_for_token(db: AsyncSession, token: str | None) -> User | None:
    if not token:
        return None
    return await db.scalar(
        select(User)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(
            AuthSession.token_hash == hash_token(token),
            AuthSession.expires_at > utcnow(),
            User.disabled.is_(False),
        )
    )


def same_origin(conn: HTTPConnection, require: bool = False) -> bool:
    """Whether the browser's Origin matches the host it is talking to.

    Compared by hostname, because reverse proxies commonly drop the port from Host.
    Non-browser clients send no Origin; `require` refuses those too.
    """
    origin = conn.headers.get("origin")
    if not origin:
        return not require
    try:
        return bool(urlsplit(origin).hostname) and urlsplit(origin).hostname == urlsplit(f"//{conn.headers.get('host', '')}").hostname
    except ValueError:
        return False


class LoginLimiter:
    """Sliding-window limit on failed logins, per account and per address."""

    WINDOW = 300
    PER_USER = 10
    PER_IP = 30

    def __init__(self) -> None:
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _count(self, key: str) -> int:
        entries = self._failures.get(key)
        if not entries:
            return 0
        cutoff = time.monotonic() - self.WINDOW
        while entries and entries[0] < cutoff:
            entries.popleft()
        if not entries:
            del self._failures[key]
            return 0
        return len(entries)

    def blocked(self, username: str, ip: str) -> bool:
        return self._count(f"u:{username}") >= self.PER_USER or self._count(f"i:{ip}") >= self.PER_IP

    def fail(self, username: str, ip: str) -> None:
        if len(self._failures) > 10_000:
            for key in list(self._failures):
                self._count(key)
        now = time.monotonic()
        self._failures[f"u:{username}"].append(now)
        self._failures[f"i:{ip}"].append(now)

    def clear(self, username: str) -> None:
        self._failures.pop(f"u:{username}", None)
