"""MITS Account / Zitadel OIDC client for the SPSM server.

The app is a public PKCE client. The code exchange happens on the server, so
the verifier never leaves the process. The app never holds a Zitadel
management token or stores the user's access token in the browser; staff get
an opaque server-side session cookie instead.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from ..config import settings
from ..roles import STAFF_ROLES
from ..schemas import Principal

SCOPE_BASE = "openid profile email offline_access"
ROLE_CLAIMS = (
    "urn:zitadel:iam:org:project:roles",
    "urn:zitadel:iam:org:roles",
)
ORG_CLAIM = "urn:zitadel:iam:user:resourceowner:id"
CLOCK_SKEW_SECONDS = 60
CACHE_SECONDS = 3600

_discovery_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_jwks_clients: dict[str, jwt.PyJWKClient] = {}


class ZitadelError(RuntimeError):
    pass


def _issuer() -> str:
    return settings.zitadel_issuer.rstrip("/")


def discovery() -> dict[str, Any]:
    """Fetch and cache the OIDC discovery document."""
    issuer = _issuer()
    if not issuer:
        raise ZitadelError("MITS Account is not configured.")
    cached = _discovery_cache.get(issuer)
    if cached and cached[0] > time.time():
        return cached[1]
    try:
        response = httpx.get(f"{issuer}/.well-known/openid-configuration", timeout=10)
        response.raise_for_status()
        data = dict(response.json())
    except (httpx.HTTPError, ValueError) as exc:
        raise ZitadelError("MITS Account could not be reached.") from exc
    _discovery_cache[issuer] = (time.time() + CACHE_SECONDS, data)
    return data


def _jwks_client() -> jwt.PyJWKClient:
    issuer = _issuer()
    client = _jwks_clients.get(issuer)
    if client is not None:
        return client
    document = discovery()
    jwks_uri = document.get("jwks_uri")
    if not jwks_uri:
        raise ZitadelError("MITS Account did not publish signing keys.")
    client = jwt.PyJWKClient(str(jwks_uri))
    _jwks_clients[issuer] = client
    return client


def scopes() -> str:
    """Scopes that select the MITS organisation and assert its project roles."""
    values = [SCOPE_BASE]
    if settings.zitadel_project_id:
        # Puts the project's role keys in the token.
        values.append(
            f"urn:zitadel:iam:org:project:id:{settings.zitadel_project_id}:aud"
        )
    if settings.zitadel_org_id:
        # Restricts the hosted login to the MITS organisation.
        values.append(f"urn:zitadel:iam:org:id:{settings.zitadel_org_id}")
    values.append("urn:zitadel:iam:user:resourceowner")
    return " ".join(values)


def authorize_url(
    *,
    state: str,
    nonce: str,
    code_challenge: str,
    redirect_uri: str,
    prompt: str | None = None,
    login_hint: str | None = None,
) -> str:
    if not settings.zitadel_client_id:
        raise ZitadelError("ZITADEL_CLIENT_ID is not configured.")
    document = discovery()
    params: dict[str, str] = {
        "client_id": settings.zitadel_client_id,
        "response_type": "code",
        "scope": scopes(),
        "redirect_uri": redirect_uri,
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    if settings.zitadel_ui_locale:
        params["ui_locales"] = settings.zitadel_ui_locale
    if prompt:
        params["prompt"] = prompt
    if login_hint:
        params["login_hint"] = login_hint
    return f"{document['authorization_endpoint']}?{urlencode(params)}"


def exchange_code(
    *, code: str, code_verifier: str, redirect_uri: str
) -> dict[str, Any]:
    if not settings.zitadel_client_id:
        raise ZitadelError("ZITADEL_CLIENT_ID is not configured.")
    document = discovery()
    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": settings.zitadel_client_id,
        "code_verifier": code_verifier,
    }
    try:
        response = httpx.post(
            document["token_endpoint"], data=payload, timeout=15
        )
    except httpx.HTTPError as exc:
        raise ZitadelError("MITS Account could not be reached.") from exc
    if response.status_code >= 400:
        raise ZitadelError(f"token exchange failed ({response.status_code})")
    return dict(response.json())


def _decode(token: str, *, verify_audience: bool) -> dict[str, Any]:
    client = _jwks_client()
    try:
        signing_key = client.get_signing_key_from_jwt(token)
    except jwt.PyJWTError as exc:
        raise ZitadelError("Malformed token.") from exc

    document = discovery()
    algorithms = document.get("id_token_signing_alg_values_supported") or ["RS256"]
    usable = [alg for alg in algorithms if alg != "none"]
    if not usable:
        raise ZitadelError("MITS Account has no usable signing algorithm.")

    options: dict[str, Any] = {
        "verify_aud": verify_audience,
        "require": ["exp", "iat", "sub", "iss"],
    }
    if verify_audience:
        options["require"].append("aud")

    try:
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=usable,
            audience=settings.zitadel_client_id if verify_audience else None,
            issuer=_issuer(),
            options=options,
            leeway=CLOCK_SKEW_SECONDS,
        )
    except jwt.PyJWTError as exc:
        raise ZitadelError("Token rejected.") from exc


def verify_id_token(id_token: str, *, nonce: str) -> dict[str, Any]:
    claims = _decode(id_token, verify_audience=True)
    if claims.get("nonce") != nonce:
        raise ZitadelError("nonce mismatch")
    return claims


def verify_access_token(access_token: str) -> dict[str, Any]:
    return _decode(access_token, verify_audience=False)


def roles_from_claims(claims: dict[str, Any]) -> list[str]:
    """Read Zitadel roles from token/userinfo claims.

    Zitadel maps each granted role to the org ids/domains it applies in;
    roles with empty mappings are not granted in the current context.
    """
    roles: set[str] = set()
    for key, value in claims.items():
        is_role_claim = key in ROLE_CLAIMS or (
            isinstance(key, str)
            and key.startswith("urn:zitadel:iam:org:project:")
            and key.endswith(":roles")
        )
        if is_role_claim and isinstance(value, dict):
            for role, mapping in value.items():
                if mapping and isinstance(mapping, (dict, list, str)):
                    roles.add(str(role))
        elif is_role_claim and isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    roles.add(item)
                elif isinstance(item, dict):
                    roles.update(str(role) for role in item)
    groups = claims.get("groups")
    if isinstance(groups, list):
        roles.update(str(group) for group in groups)
    return sorted(roles)


def fetch_userinfo(access_token: str) -> dict[str, Any]:
    """Fetch OIDC userinfo for an access token — Zitadel asserts profile
    claims (email/name) here even when the access token itself carries none."""
    if not settings.zitadel_issuer:
        return {}
    try:
        response = httpx.get(
            f"{_issuer()}/oidc/v1/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10,
        )
        if response.status_code != 200:
            return {}
        return dict(response.json())
    except (httpx.HTTPError, ValueError):
        return {}


def end_session_url(post_logout_redirect_uri: str | None = None) -> str:
    if not settings.zitadel_client_id:
        raise ZitadelError("ZITADEL_CLIENT_ID is not configured.")
    document = discovery()
    params = {"client_id": settings.zitadel_client_id}
    if post_logout_redirect_uri:
        params["post_logout_redirect_uri"] = post_logout_redirect_uri
    return f"{document['end_session_endpoint']}?{urlencode(params)}"


def validate_staff_token(token: str) -> Principal:
    """Validate a Zitadel access token (Bearer fallback for scripts/dev).

    Raises ZitadelError on invalid tokens.
    """
    claims = verify_access_token(token)

    if settings.zitadel_org_id:
        org_id = str(claims.get(ORG_CLAIM) or "")
        if org_id and org_id != settings.zitadel_org_id:
            raise ZitadelError("user is not a member of the allowed organization")

    roles = [role for role in roles_from_claims(claims) if role in STAFF_ROLES]
    required = settings.required_role_list
    if required and not set(roles).intersection(required):
        raise ZitadelError("missing required role")

    return Principal(
        auth_type="staff",
        sub=str(claims.get("sub") or ""),
        name=str(claims.get("name") or claims.get("preferred_username") or ""),
        email=str(claims.get("email") or ""),
        roles=roles,
    )
