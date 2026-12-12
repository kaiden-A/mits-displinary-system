import base64
import hashlib
import hmac
import secrets
import time
from datetime import timedelta
from urllib.parse import urlsplit

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import dev as dev_auth  # DEV ONLY — delete after testing
from ..auth import pengawas as pw
from ..auth import sessions, zitadel
from ..auth.zitadel import ORG_CLAIM, ZitadelError
from ..config import settings
from ..database import get_db
from ..models import DevUser, PengawasAccount  # DevUser DEV ONLY — delete after testing
from ..roles import MANAGER_ROLES, PENGAWAS, STAFF_ROLES
from ..schemas import PengawasLoginIn

router = APIRouter(prefix="/auth", tags=["auth"])

OAUTH_AUDIENCE = "spsm-oauth"
OAUTH_COOKIE_MAX_AGE = 600
PW_COOKIE = "pw_session"


def _set_cookie(response, name: str, value: str, max_age: int) -> None:
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/",
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
    )


def _clear_cookie(response, name: str) -> None:
    response.delete_cookie(
        name,
        path="/",
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
    )


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    return verifier, challenge


def _encode_state(payload: dict) -> str:
    return jwt.encode(
        {
            **payload,
            "aud": OAUTH_AUDIENCE,
            "iat": int(time.time()),
            "exp": int(time.time()) + OAUTH_COOKIE_MAX_AGE,
        },
        settings.app_secret,
        algorithm="HS256",
    )


def _decode_state(value: str | None) -> dict | None:
    if not value:
        return None
    try:
        return jwt.decode(
            value,
            settings.app_secret,
            algorithms=["HS256"],
            audience=OAUTH_AUDIENCE,
        )
    except jwt.PyJWTError:
        return None


def _local_path(value: str | None, default: str = "/") -> str:
    """Only allow same-site paths in a post-login redirect."""
    if not value:
        return default
    if not value.startswith("/") or value.startswith("//") or value.startswith("/\\"):
        return default
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        return default
    if parts.path == "/login" or parts.path.startswith("/login/"):
        return default
    result = parts.path or default
    if parts.query:
        result += f"?{parts.query}"
    if parts.fragment:
        result += f"#{parts.fragment}"
    return result


def _home_path(roles: list[str]) -> str:
    if set(roles).intersection(MANAGER_ROLES):
        return "/dashboard"
    if "guru_biasa" in roles:
        return "/aduan"
    return "/login?error=forbidden_role"


def _failure(code: str) -> RedirectResponse:
    response = RedirectResponse(f"/login?error={code}", status_code=302)
    _clear_cookie(response, settings.oauth_cookie_name)
    return response


def _pengawas_account(db: Session, claims: dict) -> PengawasAccount | None:
    sub = str(claims.get("sub") or "")
    if not sub.startswith(pw.PW_SUB_PREFIX):
        return None
    try:
        account_id = int(sub.removeprefix(pw.PW_SUB_PREFIX))
    except ValueError:
        return None
    return db.get(PengawasAccount, account_id)


@router.get("/login")
def login(
    request: Request,
    db: Session = Depends(get_db),
    next_path: str | None = Query(None, alias="next"),
    prompt: str | None = Query(None),
):
    next_value = _local_path(next_path, default="")
    prompt_value = prompt if prompt in {"login", "select_account"} else None

    if not prompt_value:
        existing = sessions.session_principal(
            db, request.cookies.get(settings.session_cookie_name)
        )
        if existing:
            return RedirectResponse(
                next_value or _home_path(existing.roles), status_code=302
            )

    if not settings.zitadel_client_id:
        return _failure("idp_unavailable")

    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)

    try:
        url = zitadel.authorize_url(
            state=state,
            nonce=nonce,
            code_challenge=challenge,
            redirect_uri=settings.zitadel_redirect_uri,
            prompt=prompt_value,
        )
    except ZitadelError:
        return _failure("idp_unavailable")

    response = RedirectResponse(url, status_code=302)
    _set_cookie(
        response,
        settings.oauth_cookie_name,
        _encode_state(
            {
                "state": state,
                "nonce": nonce,
                "code_verifier": verifier,
                "next": next_value,
            }
        ),
        OAUTH_COOKIE_MAX_AGE,
    )
    return response


@router.get("/callback")
def callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    payload = _decode_state(request.cookies.get(settings.oauth_cookie_name))

    if error:
        return _failure("access_denied")
    if (
        payload is None
        or not code
        or not state
        or not hmac.compare_digest(str(payload.get("state") or ""), state)
    ):
        return _failure("invalid_state")

    verifier = str(payload.get("code_verifier") or "")
    nonce = str(payload.get("nonce") or "")
    if not verifier or not nonce:
        return _failure("invalid_state")

    try:
        tokens = zitadel.exchange_code(
            code=code,
            code_verifier=verifier,
            redirect_uri=settings.zitadel_redirect_uri,
        )
    except ZitadelError:
        return _failure("token_exchange_failed")

    id_token = tokens.get("id_token")
    if not isinstance(id_token, str) or not id_token:
        return _failure("invalid_token")
    try:
        claims = zitadel.verify_id_token(id_token, nonce=nonce)
    except ZitadelError:
        return _failure("invalid_token")

    # The project may live in an owner org and be granted to MITS. The org
    # scope selects MITS; this claim is the enforcement check when present.
    resource_owner = str(claims.get(ORG_CLAIM) or "")
    if settings.zitadel_org_id and resource_owner and resource_owner != settings.zitadel_org_id:
        return _failure("forbidden_org")

    roles = zitadel.roles_from_claims(claims)
    access_token = tokens.get("access_token")
    email = str(claims.get("email") or "")
    name = str(
        claims.get("name")
        or claims.get("preferred_username")
        or (email.split("@")[0] if email else "")
    )

    if isinstance(access_token, str) and access_token and (not roles or not email or not name):
        info = zitadel.fetch_userinfo(access_token)
        if not roles:
            roles = zitadel.roles_from_claims(info)
        if not email:
            email = str(info.get("email") or "")
        if not name:
            name = str(info.get("name") or info.get("preferred_username") or name)

    if isinstance(access_token, str) and access_token and not roles:
        try:
            roles = zitadel.roles_from_claims(
                zitadel.verify_access_token(access_token)
            )
        except ZitadelError:
            roles = []

    roles = [role for role in roles if role in STAFF_ROLES]
    required = settings.required_role_list
    if required and not set(roles).intersection(required):
        return _failure("forbidden_role")

    sub = str(claims.get("sub") or "")
    if not sub:
        return _failure("invalid_token")

    sessions.upsert_staff_user(
        db,
        sub=sub,
        name=name,
        email=email,
        roles=roles,
    )

    # Session fixation: never reuse a session token that existed before login.
    old_token = request.cookies.get(settings.session_cookie_name)
    if old_token:
        sessions.revoke_session(db, old_token)
    sessions.purge_expired_sessions(db)

    token = sessions.create_staff_session(
        db,
        sub=sub,
        name=name,
        email=email,
        roles=roles,
        user_agent=request.headers.get("user-agent"),
        ip=request.client.host if request.client else None,
    )

    target = _local_path(str(payload.get("next") or ""), default="") or _home_path(roles)
    response = RedirectResponse(target, status_code=302)
    _set_cookie(
        response,
        settings.session_cookie_name,
        token,
        int(timedelta(hours=max(1, settings.staff_session_hours)).total_seconds()),
    )
    _clear_cookie(response, PW_COOKIE)
    _clear_cookie(response, settings.oauth_cookie_name)
    return response


@router.get("/me")
def me(request: Request, db: Session = Depends(get_db)):
    staff_token = request.cookies.get(settings.session_cookie_name)
    principal = sessions.session_principal(db, staff_token)
    if principal:
        expires = sessions.session_expires_at(db, staff_token)
        return {
            "auth_type": principal.auth_type,
            "sub": principal.sub,
            "name": principal.name,
            "email": principal.email,
            "roles": principal.roles,
            "expires_at": int(expires.timestamp()) if expires else 0,
        }

    pw_token = request.cookies.get(PW_COOKIE)
    claims = pw.decode_session_token(pw_token) if pw_token else None
    if claims:
        account = _pengawas_account(db, claims)
        if account and account.active and not pw.is_locked(account):
            return {
                "auth_type": "pengawas",
                "sub": str(claims.get("sub") or ""),
                "name": str(claims.get("name") or account.full_name),
                "email": str(claims.get("email") or account.email),
                "roles": [PENGAWAS],
                "expires_at": int(claims.get("exp") or 0),
            }

    raise HTTPException(status_code=401, detail="not authenticated")


@router.get("/logout")
@router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    staff_token = request.cookies.get(settings.session_cookie_name)
    if staff_token:
        sessions.revoke_session(db, staff_token)
        try:
            target = zitadel.end_session_url(settings.zitadel_post_logout_uri)
        except ZitadelError:
            target = "/login"
        response = RedirectResponse(target, status_code=302)
        _clear_cookie(response, settings.session_cookie_name)
        _clear_cookie(response, settings.oauth_cookie_name)
        _clear_cookie(response, PW_COOKIE)
        return response

    if request.cookies.get(PW_COOKIE):
        response = RedirectResponse("/login-pengawas", status_code=302)
        _clear_cookie(response, PW_COOKIE)
        return response

    return RedirectResponse("/login", status_code=302)


# DEV ONLY — local staff login to simulate roles. DELETE AFTER TESTING.
@router.post("/dev/login")
def dev_login(
    payload: PengawasLoginIn,
    request: Request,
    db: Session = Depends(get_db),
):
    if not settings.dev_login_enabled:
        raise HTTPException(status_code=404, detail="dev login disabled")
    user = db.scalar(select(DevUser).where(DevUser.email == payload.email.lower()))
    if not user or not pw.verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="invalid credentials")

    old_token = request.cookies.get(settings.session_cookie_name)
    if old_token:
        sessions.revoke_session(db, old_token)

    token = sessions.create_staff_session(
        db,
        sub=f"{dev_auth.DEV_SUB_PREFIX}{user.email}",
        name=user.full_name,
        email=user.email,
        roles=[user.role],
        user_agent=request.headers.get("user-agent"),
        ip=request.client.host if request.client else None,
    )
    response = JSONResponse(
        {
            "ok": True,
            "user": {
                "name": user.full_name,
                "email": user.email,
                "roles": [user.role],
            },
        }
    )
    _set_cookie(
        response,
        settings.session_cookie_name,
        token,
        int(timedelta(hours=max(1, settings.staff_session_hours)).total_seconds()),
    )
    _clear_cookie(response, PW_COOKIE)
    return response


@router.post("/pengawas/login")
def pengawas_login(
    payload: PengawasLoginIn,
    request: Request,
    db: Session = Depends(get_db),
):
    account = db.scalar(
        select(PengawasAccount).where(PengawasAccount.email == payload.email.lower())
    )
    if not account or not account.active:
        raise HTTPException(status_code=401, detail="invalid credentials")
    if pw.is_locked(account):
        raise HTTPException(status_code=423, detail="account locked, try again later")
    if not pw.verify_password(payload.password, account.password_hash):
        pw.record_failure(db, account)
        raise HTTPException(status_code=401, detail="invalid credentials")

    pw.reset_failures(db, account)
    token = pw.create_session_token(account)
    response = JSONResponse(
        {
            "ok": True,
            "expires_in": settings.pengawas_session_minutes * 60,
            "session_minutes": settings.pengawas_session_minutes,
            "user": {
                "name": account.full_name,
                "email": account.email,
                "role": PENGAWAS,
            },
        }
    )
    _set_cookie(
        response,
        PW_COOKIE,
        token,
        settings.pengawas_session_minutes * 60,
    )
    _clear_cookie(response, settings.session_cookie_name)
    return response


@router.get("/pengawas/logout")
@router.post("/pengawas/logout")
def pengawas_logout():
    response = RedirectResponse("/login-pengawas", status_code=302)
    _clear_cookie(response, PW_COOKIE)
    _clear_cookie(response, settings.session_cookie_name)
    return response
