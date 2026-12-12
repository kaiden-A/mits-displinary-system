"""Server-side sessions for MITS Account staff.

The browser holds a random token in an HttpOnly cookie; the database stores
only its sha256 hash. Sessions are revoked on logout and checked on every
request, so a stale cookie cannot outlive a role change or a sign-out.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import StaffSession, StaffUser
from ..schemas import Principal

LAST_USED_THROTTLE = timedelta(minutes=5)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def upsert_staff_user(
    db: Session,
    *,
    sub: str,
    name: str,
    email: str,
    roles: list[str],
) -> StaffUser:
    """Keep the local staff directory in step with the token claims."""
    user = db.get(StaffUser, sub)
    if user is None:
        user = StaffUser(
            sub=sub,
            email=email,
            full_name=name,
            roles=sorted(set(roles)),
        )
        db.add(user)
    else:
        if email:
            user.email = email
        if name:
            user.full_name = name
        if roles:
            user.roles = sorted(set(roles))
    db.flush()
    return user


def create_staff_session(
    db: Session,
    *,
    sub: str,
    name: str,
    email: str,
    roles: list[str],
    user_agent: str | None = None,
    ip: str | None = None,
) -> str:
    token = new_session_token()
    now = _now()
    row = StaffSession(
        token_hash=hash_token(token),
        sub=sub,
        name=name,
        email=email,
        roles=sorted(set(roles)),
        created_at=now,
        expires_at=now + timedelta(hours=max(1, settings.staff_session_hours)),
        last_used_at=now,
        user_agent=(user_agent or "")[:400] or None,
        ip=(ip or "")[:64] or None,
    )
    db.add(row)
    db.commit()
    return token


def get_staff_session(db: Session, token: str | None) -> StaffSession | None:
    if not token:
        return None
    row = db.scalar(
        select(StaffSession).where(StaffSession.token_hash == hash_token(token))
    )
    if row is None:
        return None
    now = _now()
    if row.revoked_at is not None or (_aware(row.expires_at) or now) <= now:
        return None
    last_used = _aware(row.last_used_at)
    if last_used is None or now - last_used > LAST_USED_THROTTLE:
        row.last_used_at = now
        db.commit()
    return row


def session_principal(db: Session, token: str | None) -> Principal | None:
    row = get_staff_session(db, token)
    if row is None:
        return None
    return Principal(
        auth_type="staff",
        sub=row.sub,
        name=row.name,
        email=row.email,
        roles=[str(role) for role in (row.roles or [])],
    )


def session_expires_at(db: Session, token: str | None) -> datetime | None:
    row = get_staff_session(db, token)
    if row is None:
        return None
    return _aware(row.expires_at)


def revoke_session(db: Session, token: str | None) -> None:
    if not token:
        return
    row = db.scalar(
        select(StaffSession).where(StaffSession.token_hash == hash_token(token))
    )
    if row is None or row.revoked_at is not None:
        return
    row.revoked_at = _now()
    db.commit()


def purge_expired_sessions(db: Session) -> None:
    cutoff = _now() - timedelta(days=1)
    db.execute(delete(StaffSession).where(StaffSession.expires_at < cutoff))
    db.commit()
