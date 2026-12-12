# MITS Account authentication (current implementation)

> **Status:** This document describes the live SPSM auth flow. The old
> Next.js route-handler blueprint (PKCE exchange in `app/api/auth/*`, access
> token inside a signed JWT cookie) has been removed. FastAPI now owns the
> Zitadel code exchange and the server-side session, matching MITS IAM and
> Log Tugas.

## Flow

```
Browser                    Next (same origin)                 FastAPI                       Zitadel
  │                              │                                │                            │
  │ GET /api/auth/login ────────▶│ rewrite /api/auth/* ──────────▶│ build PKCE + state/nonce   │
  │                              │                                │ 302 ───────────────────────▶│
  │◀─────────────────────────────┴────────────────────────────────┴────────────────────────────│
  │                 MITS Account hosted login (org-scoped)                                     │
  │ GET /api/auth/callback?code=…&state=… ───────────────────────▶│ verify state               │
  │                                                               │ exchange code              │
  │                                                               │ verify ID token (JWKS)     │
  │                                                               │ read roles + org claim     │
  │                                                               │ upsert staff_users         │
  │                                                               │ create staff_sessions row  │
  │◀────────────────────── 302 + spsm_session cookie ─────────────│                            │
  │ GET /dashboard ──────────────▶│ server component ─────────────▶│ GET /auth/me (cookie)      │
  │◀──────────────────────────────┴────────────────────────────────┴────────────────────────────│
```

## Endpoints (FastAPI)

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/auth/login` | Create PKCE/state/nonce, store the signed 10-minute `spsm_oauth` cookie, redirect to Zitadel |
| `GET` | `/auth/callback` | Verify state, exchange the code, verify the ID token, check the org claim, require an allowed role, upsert `staff_users`, create `staff_sessions`, set `spsm_session` |
| `GET` | `/auth/me` | Return `{auth_type, sub, name, email, roles, expires_at}` for the staff or pengawas cookie |
| `GET/POST` | `/auth/logout` | Revoke the session row, clear cookies, redirect to Zitadel `end_session` |
| `POST` | `/auth/dev/login` | Dev-only local staff session |
| `POST` | `/auth/pengawas/login` | Local kiosk login; sets the 15-minute `pw_session` cookie |
| `GET/POST` | `/auth/pengawas/logout` | Clear the kiosk cookie and return to `/login-pengawas` |

The browser calls these through the Next rewrite:

```text
/api/auth/:path*  →  ${API_URL}/auth/:path*
```

The redirect URI registered in Zitadel is the **Next public origin**:

```text
http://localhost:3000/api/auth/callback
https://<production-host>/api/auth/callback
```

## Environment (server/.env)

```bash
ZITADEL_ISSUER=https://<instance>.zitadel.cloud
ZITADEL_CLIENT_ID=<public PKCE client id>
ZITADEL_ORG_ID=<MITS organization id>
ZITADEL_PROJECT_ID=<project id>
ZITADEL_REDIRECT_URI=http://localhost:3000/api/auth/callback
ZITADEL_POST_LOGOUT_URI=http://localhost:3000
ZITADEL_UI_LOCALE=ms
ZITADEL_REQUIRED_ROLE=pentadbir,ketua_guru_disiplin,guru_disiplin,guru_biasa,super_admin

APP_SECRET=<32+ random chars>
SESSION_COOKIE_NAME=spsm_session
OAUTH_COOKIE_NAME=spsm_oauth
STAFF_SESSION_HOURS=12
COOKIE_SECURE=false
APP_URL=http://localhost:3000
```

`APP_SECRET` signs the short-lived OAuth state cookie and the pengawas JWT.

## Sessions

- **Staff:** `spsm_session` is a random token. The database stores only its
  sha256 hash in `staff_sessions`. The row carries `sub`, name, email, a roles
  snapshot, expiry, and revocation. **No access token is stored in a browser
  cookie.**
- **Pengawas:** `pw_session` is a 15-minute HS256 JWT, tied to a local
  `pengawas_accounts` row. The account must be active and unlocked on every
  request.
- Logout revokes the staff row and clears both cookies.

## Roles

| Role | Access |
|---|---|
| `guru_biasa` | File B01; sees own cases |
| `guru_disiplin` | Discipline operations, B02, B04, documents |
| `ketua_guru_disiplin` | Same operational access as `guru_disiplin`, one level above |
| `pentadbir` | Operations + B06 signing + pengawas accounts |
| `super_admin` | Everything in-app |
| `pengawas` | Local kiosk account; B03 only |

Hierarchy: **pentadbir → ketua_guru_disiplin → guru_disiplin → guru_biasa**.
`pentadbir` remains the sole B06 signer.

## Client responsibilities

- `client/lib/session.ts` calls FastAPI `/auth/me` with the incoming cookie;
  it never decodes or trusts a browser token.
- `client/lib/api.ts` and `client/app/api/proxy/[...path]` forward the cookie.
- `client/middleware.ts` is a **cookie-presence** UX guard only. Real
  authorization is always FastAPI-side.
- Pages call `requireSession()` and redirect; `AppShell` also redirects a
  role that opens a route it cannot use.

## Security checklist

- [ ] PKCE S256; verifier exists only in the signed 10-minute `spsm_oauth` cookie.
- [ ] `state` compared with `hmac.compare_digest`.
- [ ] ID token verified against JWKS with `iss`, `aud=client_id`, `nonce`, and 60s leeway.
- [ ] A present resource-owner claim must equal `ZITADEL_ORG_ID`; a missing claim is allowed because the org scope already selected MITS.
- [ ] At least one role in `ZITADEL_REQUIRED_ROLE` is required.
- [ ] Session cookie is HttpOnly, SameSite=Lax, Secure in production.
- [ ] Logout revokes the DB session and visits Zitadel `end_session`.
- [ ] `/auth/me` never returns the Zitadel access token.
