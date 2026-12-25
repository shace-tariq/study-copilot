"""Passwords (scrypt), opaque session tokens (stored hashed) and a login throttle."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import LoginSession, User, utcnow

_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${key.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, key = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
    except ValueError:  # e.g. a guest account, which has no password
        return False
    return hmac.compare_digest(got.hex(), key)


# Checked when the email is unknown, so response time doesn't reveal who has an account.
DUMMY_HASH = hash_password(secrets.token_hex(8))


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, user: User, hours: int) -> str:
    token = secrets.token_urlsafe(32)
    db.add(LoginSession(token_hash=_digest(token), user_id=user.id, expires_at=utcnow() + timedelta(hours=hours)))
    db.commit()
    return token


def user_for_token(db: Session, token: str) -> User | None:
    return db.scalar(select(User).join(LoginSession, LoginSession.user_id == User.id)
                     .where(LoginSession.token_hash == _digest(token), LoginSession.expires_at >= utcnow()))


def end_session(db: Session, token: str) -> None:
    row = db.get(LoginSession, _digest(token))
    if row:
        db.delete(row)
        db.commit()


class Throttle:
    """At most `limit` failures per key in `window` seconds. In memory: per process."""

    def __init__(self, limit: int = 5, window: int = 900):
        self.limit, self.window = limit, window
        self._hits: dict[str, list[float]] = defaultdict(list)

    def blocked(self, key: str) -> bool:
        cutoff = time.monotonic() - self.window
        recent = [t for t in self._hits.get(key, []) if t > cutoff]
        if recent:
            self._hits[key] = recent
        else:
            self._hits.pop(key, None)
        return len(recent) >= self.limit

    def fail(self, key: str) -> None:
        self._hits[key].append(time.monotonic())

    def clear(self, key: str) -> None:
        self._hits.pop(key, None)
