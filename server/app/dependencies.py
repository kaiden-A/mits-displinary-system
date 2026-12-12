from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .auth import sessions
from .auth.dev import DEV_SUB_PREFIX  # DEV ONLY
from .auth.pengawas import PW_SUB_PREFIX, decode_session_token, is_locked
from .auth.zitadel import ZitadelError, validate_staff_token
from .config import settings
from .database import get_db
from .models import PengawasAccount
from .roles import PENGAWAS, STAFF_ROLES
from .schemas import Principal

bearer_scheme = HTTPBearer(auto_error=False)
PW_COOKIE = "pw_session"


def _pengawas_principal(db: Session, token: str | None) -> Principal | None:
    claims = decode_session_token(token) if token else None
    if not claims:
        return None
    sub = str(claims.get("sub") or "")
    if not sub.startswith(PW_SUB_PREFIX):
        return None
    try:
        account_id = int(sub.removeprefix(PW_SUB_PREFIX))
    except ValueError:
        return None
    account = db.get(PengawasAccount, account_id)
    if account is None or not account.active or is_locked(account):
        return None
    return Principal(
        auth_type="pengawas",
        sub=sub,
        name=account.full_name,
        email=account.email,
        roles=[PENGAWAS],
    )


def get_current_principal(
    request: Request,
    db: Session = Depends(get_db),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Principal:
    """Resolve the caller from the staff session, the pengawas kiosk cookie,
    or a Bearer token (dev login and scripts)."""
    principal = sessions.session_principal(
        db, request.cookies.get(settings.session_cookie_name)
    )
    if principal is not None:
        return principal

    principal = _pengawas_principal(db, request.cookies.get(PW_COOKIE))
    if principal is not None:
        return principal

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="missing session"
        )

    token = credentials.credentials

    # DEV ONLY — local staff login to simulate roles. DELETE AFTER TESTING.
    try:
        dev_claims = decode_session_token(token)
        if dev_claims and str(dev_claims.get("sub", "")).startswith(DEV_SUB_PREFIX):
            return Principal(
                auth_type="staff",
                sub=str(dev_claims["sub"]),
                name=str(dev_claims.get("name") or ""),
                email=str(dev_claims.get("email") or ""),
                roles=[str(role) for role in (dev_claims.get("roles") or [])],
            )
    except Exception:
        pass

    try:
        return validate_staff_token(token)
    except ZitadelError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"invalid token: {exc}",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid token",
        ) from exc


def require_roles(*roles: str):
    """Dependency factory — requires the principal to hold at least one of the roles."""

    def checker(principal: Principal = Depends(get_current_principal)) -> Principal:
        if not set(principal.roles).intersection(roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"requires one of roles: {', '.join(roles)}",
            )
        return principal

    return checker


def require_staff(principal: Principal = Depends(get_current_principal)) -> Principal:
    if principal.auth_type != "staff" or not set(principal.roles).intersection(STAFF_ROLES):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="staff only")
    return principal


def get_optional_db() -> Session:
    yield from get_db()
