# MITS SPSM — System Architecture

> **Sistem Pembangunan Sahsiah Murid (SPSM) · Maahad Integrasi Tahfiz Selangor (MITS)**
> This document is the research + design blueprint for the production system. It supersedes the `sample/` prototype as the source of truth for architecture. Business rules and workflow logic were validated in `sample/` (see `sample/tests/reports/`) and are ported here.

---

## 1. Overview

| Layer | Technology | Location |
|---|---|---|
| Frontend | Next.js (App Router, TypeScript, Tailwind) | `client/` |
| Backend | FastAPI (Python 3.13+, SQLAlchemy 2, Pydantic v2) | `server/src/server/` |
| Database | PostgreSQL (Neon) | via `DATABASE_URL` |
| AuthN — staff | Zitadel / MITS Account (OIDC Authorization Code + PKCE, FastAPI-owned code exchange + server-side session) | `server/app/auth/zitadel.py`, `server/app/auth/sessions.py` |
| AuthN — pengawas | **Local email+password (FastAPI)** — kiosk mode | dual auth, see §3 |
| Email / push | **Brevo** (`POST https://api.brevo.com/v3/smtp/email`) | `server/app/services/email_service.py` |
| Student master data | External MITS student server (read-only API) | proxied + cached, §6.5 |

### Roles

| Role | Meaning | Auth |
|---|---|---|
| `guru_biasa` | Ordinary teacher — files complaints (B01) | Zitadel |
| `pengawas` | Prefect — issues Kad Peringatan (B03) only | **Local account** |
| `guru_disiplin` | Discipline teacher — full operational control, **can also file B01** | Zitadel |
| `ketua_guru_disiplin` | Head of discipline — same operational access as `guru_disiplin`, one level above | Zitadel |
| `pentadbir` | Administrator — everything operational + **files B01** + **sole signer of B06** + manages pengawas accounts | Zitadel (MFA) |
| `super_admin` | Everything in-app | Zitadel (MFA) |

Hierarchy: **`pentadbir` → `ketua_guru_disiplin` → `guru_disiplin` → `guru_biasa`**. Staff roles are **Zitadel project roles** (assigned in the Zitadel console). Pengawas accounts are **local rows** in the app database (managed in-app by pentadbir/super_admin).

---

## 2. Authentication

### 2.1 Staff — MITS Account / Zitadel OIDC

The FastAPI server owns the Authorization Code + PKCE flow (the browser never
sees the code verifier or the Zitadel access token). Full flow in
`client/zitadel.md`. Summary:

1. `GET /auth/login` (through the Next rewrite `/api/auth/login`) builds the
   authorize URL (PKCE S256, state, nonce, org scope
   `urn:zitadel:iam:org:id:{ZITADEL_ORG_ID}`, project audience scope), stores a
   signed 10-minute `spsm_oauth` cookie, and redirects to MITS Account.
2. Zitadel redirects back to `/api/auth/callback` → FastAPI verifies `state`
   with `hmac.compare_digest`, exchanges the code, verifies the **ID token**
   (JWKS signature, pinned issuer, `aud=client_id`, nonce, 60s leeway), and
   checks the resource-owner org claim.
3. Roles are read from the token (`urn:zitadel:iam:org:project:roles`), with
   access-token/userinfo fallback. At least one role in
   `ZITADEL_REQUIRED_ROLE` is required.
4. FastAPI upserts the `staff_users` directory and creates a **server-side
   session row** (`staff_sessions`). The browser receives only a random token
   in an `httpOnly` `spsm_session` cookie; the DB stores its sha256 hash.
5. `middleware.ts` checks cookie presence only. Every page calls
   `/auth/me` and FastAPI enforces roles and ownership on every request.
6. Logout revokes the session row, clears the cookie, and redirects to
   Zitadel’s `end_session` endpoint.
7. **MFA is enforced in the Zitadel console for `pentadbir` and `super_admin`**
   (they hold signing and user-management power).

### 2.2 Pengawas — local credentials (kiosk mode)

Rationale (decision log): pengawas cannot bring phones to school (no MFA), they use public/shared computers, and only 1–3 pengawas accounts exist (they key in the reporting pengawas' name manually). Zitadel SSO would leave a lingering SSO session on a public browser — unacceptable.

Flow:

```
Public PC browser          Next.js                  FastAPI
     │  POST /login-pengawas (email+password)       │
     │─────────────────────────────────────────────▶│  verify against pengawas_accounts
     │                                              │  (argon2 hash, lockout check)
     │◀────────────────────── 200 { jwt (15 min) }  │
     │  sets httpOnly cookie "pw_session" (15 min)  │
     │   GET /kad (middleware checks pw_session cookie)   │
```

- Password hashes: **argon2** (`pengawas_accounts.password_hash`).
- Session: **15-minute absolute JWT** (HS256, `APP_SECRET`), **no refresh** — must re-login after 15 min.
- Lockout: 5 failed attempts → locked 15 minutes (`failed_attempts`, `locked_until`).
- Kiosk hardening: visible countdown in UI, `Cache-Control: no-store` on pengawas pages, mandatory logout button, optional IP binding (config flag), every action audited with the manual reporter name.
- Account management: in-app page (pentadbir/super_admin): create, reset password, lock/unlock.

### 2.3 API authentication

- Staff browser → Next `apiFetch` / `/api/proxy` → FastAPI with the
  `spsm_session` cookie. FastAPI resolves the session row on every request.
- Pengawas browser → FastAPI with the 15-minute `pw_session` cookie; the cookie
  JWT is validated and the account must be active and unlocked.
- Bearer tokens are accepted only as a fallback for dev login and scripts.
- FastAPI `deps.py` yields a `Principal {auth_type, sub, name, email, roles}`.

---

## 3. Authorization & UI Gating

Port of the sample's `canAct` / `canAccessRoute` / `visibleDocs` / `flowPanels` — enforced **both** server-side (per-endpoint) and client-side (UI).

### 3.1 Route access (`canAccessRoute`)

| Route | guru_biasa | pengawas | guru_disiplin | pentadbir | super_admin |
|---|---|---|---|---|---|
| `/dashboard` | — | — | ✅ | ✅ | ✅ |
| `/aduan` (B01) | ✅ | — | ✅ | ✅ | ✅ |
| `/kad` (B03) | — | ✅ | — | — | ✅ |
| `/kes/[id]` | own only | — | ✅ | ✅ | ✅ |
| `/murid`, `/murid/[id]` | own only | — | ✅ | ✅ | ✅ |
| `/katalog` | ✅ | — | ✅ | ✅ | ✅ |
| `/pengawas-accounts` | — | — | — | ✅ | ✅ |

> `ketua_guru_disiplin` has the same route/action access as `guru_disiplin`; it does not sign B06 or manage pengawas accounts.

### 3.2 Action permissions (`canAct`) — enforced in the FastAPI state machine

| Action | Roles |
|---|---|
| `startInvestigation, confirm, dismiss, approveWarning, rejectWarning, record, ack, prepare, approve, execute, notify, meeting, close` | guru_disiplin, ketua_guru_disiplin, pentadbir, super_admin |
| `sign` (B06) | **pentadbir, super_admin** |
| File B01 | guru_biasa, guru_disiplin, ketua_guru_disiplin, pentadbir, super_admin |
| File B03 | pengawas, super_admin |
| B02 fill | guru_biasa (own >5 case), guru_disiplin, ketua_guru_disiplin, pentadbir, super_admin |
| Manage pengawas accounts | pentadbir, super_admin |

### 3.3 Document visibility (`visibleDocs`)

| Role | Docs |
|---|---|
| guru_biasa | b01, b02 (own case) |
| pengawas | b03 |
| guru_disiplin / pentadbir / super_admin | all (B01–B08, B04 register, Kad SPSM) |

### 3.4 Ownership scoping

`guru_biasa` sees **only cases where `case.reporter_sub == principal.sub`**. `guru_disiplin`/`pentadbir`/`super_admin` see all cases. Enforcement is server-side in the cases router (never trust client-side hiding alone).

---

## 4. Workflow State Machine

Ported verbatim from the sample (`sample/assets/js/workflow.js`), server-side in `services/workflow.py`.

**Statuses:** `REPORTED → INVESTIGATING → CONFIRMED → RECORDED → STUDENT_ACK → ACTION_PREPARED → PRINCIPAL_APPROVAL → EXECUTED → PARENT_NOTIFIED → MEETING → CLOSED` (+ terminal `DISMISSED`).

**Entry sources:** `COMPLAINT` (B01), `PREFECT_WARNING` (B03), `SPOT_CHECK`.

**Rules (all tested in the sample suite):**
- Guru aduan **≤5 mata** → auto `RECORDED` (direct to B04), no B02.
- Guru aduan **>5 mata** → `REPORTED` → needs B02 siasatan; **anyone** (guru pengadu, guru_disiplin, pentadbir, super_admin) may fill B02 — **multiple B02 per case**, each tracked with `fill_by`/`fill_role`/`filled_at`.
- Pengawas B03 → `REPORTED` → `approveWarning` (→ `RECORDED`) or `rejectWarning` (→ `DISMISSED`). Max **5 mata**, only ≤5-mata offences.
- Spot check → B02 (by disiplin staff) → confirm → `RECORDED`.
- Heavy path (≥10 mata): B05 pengakuan → B06/B08 sediakan → **pentadbir signs B06** → hukuman → maklum ibu bapa → (pertemuan?) → `CLOSED`.
- Light path (<10 mata): `RECORDED → EXECUTED → CLOSED`.
- Transitions validate `from` status + `src` source + role, exactly like the sample (guards added from test findings).

---

## 5. Email Notifications (Brevo)

`services/email_service.py` → `POST https://api.brevo.com/v3/smtp/email` with
`api-key: BREVO_API_KEY`, a verified `EMAIL_FROM`, and HTML + plain-text parts
from `server/app/templates/emails/`.

| Event | Recipient(s) | Trigger |
|---|---|---|
| Aduan B01 baharu | guru_disiplin, ketua_guru_disiplin, pentadbir (super_admin optional copy) | `POST /cases` (COMPLAINT) |
| Kad Peringatan menunggu semakan | guru_disiplin, ketua_guru_disiplin, pentadbir | `POST /cases` (PREFECT_WARNING) |
| B03 disahkan / ditolak | pengawas reporter (local account email) | `approveWarning` / `rejectWarning` |
| B06 surat ditandatangani | ibu bapa/penjaga (`b06.emelIbuBapa`) | `sign` |
| Ibu bapa dipanggil | ibu bapa/penjaga | `meeting` |

- Recipients are resolved from `staff_users.roles` (cached at login), with
  `DISCIPLINE_NOTIFY_EMAILS` as a fallback. The parent address comes from the
  B06 form or `PARENT_NOTIFICATION_EMAIL`.
- Sends are best-effort: a Brevo failure is logged and never rolls back a case.
- `EMAIL_ENABLED=false` or a missing `BREVO_API_KEY` turns on mock logging.
  `DEV_EMAIL_RECIPIENTS` redirects all test mail to one safe address.
- Setup details: `server/email.md`. Zitadel’s own password-reset/verification
  emails can separately be pointed at Brevo SMTP in the Zitadel console.

> Note: student API has **no parent email**. The B06 form now captures an
> optional parent/guardian email. In-app notifications (`notifications` table)
> are still stored so staff have an inbox regardless of email deliverability.

---

## 6. Backend (FastAPI)

### 6.1 Layout (matches `server/project_folder.md`)

```
server/
├── alembic/               # Alembic migrations (env.py, versions/)
├── app/                   # application package — entry point: server = "app:main"
│   ├── __init__.py        # main() -> uvicorn app.main:app
│   ├── main.py            # app factory, CORS, router mounting, /health
│   ├── config.py          # pydantic-settings (reads server/.env)
│   ├── database.py        # SQLAlchemy engine/session/Base
│   ├── dependencies.py    # Principal model, staff session + pengawas cookie, require_roles
│   ├── models/            # SQLAlchemy models (case.py, pengawas.py, student.py)
│   ├── schemas/           # Pydantic request/response models (auth.py, cases.py, catalogue.py, notifications.py)
│   ├── seed.py            # offences catalogue + SPSM ladder (ported from sample)
│   ├── auth/
│   │   ├── zitadel.py     # OIDC discovery, PKCE URL, code exchange, JWKS verification, roles
│   │   ├── sessions.py    # staff_sessions rows, token hashing, revocation, staff_users upsert
│   │   ├── pengawas.py    # argon2 verify, lockout, 15-min session JWT
│   │   └── dev.py         # DEV ONLY — local role simulation
│   ├── services/
│   │   ├── workflow.py    # state machine (statuses, transitions, pathFor, needsB02)
│   │   ├── cases_service.py
│   │   ├── students_service.py   # sync/cache from student server
│   │   └── email_service.py      # Brevo sender + notification mapping
│   └── routers/
│       ├── auth.py        # /auth/login, /auth/callback, /auth/me, /auth/logout, /auth/pengawas/*
│       ├── accounts.py    # /accounts/pengawas (pentadbir/super_admin)
│       ├── students.py    # /students (cache, filters), /students/{id}, /students/sync
│       ├── offences.py    # /offences, /spsm/ladder
│       ├── cases.py       # /cases CRUD + /cases/{id}/b02 + /transitions + /docs + /events
│       └── notifications.py  # /notifications (own inbox)
├── alembic.ini
└── pyproject.toml         # [project.scripts] server = "app:main"; [tool.uv.build-backend] module-name="app"
```

### 6.2 Data model (Postgres)

| Table | Purpose |
|---|---|
| `staff_users` | directory/projection of MITS Account staff (sub, email, name, cached roles) |
| `staff_sessions` | server-side staff sessions (token_hash, sub, roles snapshot, expiry, revoked_at, last_used_at) |
| `pengawas_accounts` | email, password_hash (argon2), full_name, active, failed_attempts, locked_until |
| `students_cache` | mirror of student-server rows (id, ic_number, name, gender, tingkatan, kelas, birth_year, year, synced_at) |
| `cases` | id, seq, source, status, student_source_id, **student_snapshot JSONB** (identity at offence time), reporter_sub/name/role, points, details, warning_level, meeting JSONB, created_at, updated_at |
| `case_offences` | case_id, code, name, points |
| `case_events` | case_id, ts, text, by_name, by_role (audit timeline) |
| `b02_forms` | case_id, fill_by, fill_role, filled_at, fields JSONB |
| `case_docs` | case_id, doc_code, data JSONB (b01/b03/b05/b06/b07/b08) |
| `notifications` | recipient_sub/role, type, case_id, text, read, created_at |

### 6.3 Auth dependencies

- **Staff:** `get_current_principal` reads the `spsm_session` cookie, hashes the
  token, and loads the `staff_sessions` row. Expired/revoked sessions are
  rejected. Roles come from the session’s cached role snapshot.
- **Pengawas:** reads the `pw_session` cookie, validates the HS256 JWT, and
  verifies the `pengawas_accounts` row is active and unlocked. Role fixed to
  `pengawas`.
- **Bearer fallback:** dev login and scripts only. Zitadel access tokens are
  still validated against `ZITADEL_ISSUER` + JWKS, with the org claim and
  required-role checks.

### 6.4 Cases API (summary)

```
POST   /cases                    # B01 / B03 / SPOT_CHECK (auto-record ≤5 complaint)
GET    /cases                    # role-scoped list (own vs all), status filters
GET    /cases/{id}               # detail + events + b02 forms + docs
POST   /cases/{id}/b02           # add tracked B02 (any authorized filler)
POST   /cases/{id}/transitions   # {action} — server-side state machine, role+from+src guard
PATCH  /cases/{id}/docs          # save B05/B06/B07/B08 fields
GET    /cases/{id}/events        # timeline
```

### 6.5 Student master data

- Read-only proxy to `https://mits-student-server-1088310577603.asia-southeast1.run.app` (`GET /api/v1/students/` with filters, `GET /api/v1/students/{id}`).
- **Hybrid storage** (decision log): students are **cached** in `students_cache` (periodic sync + on-demand), cases store a **snapshot** of the student's identity so history survives transfer/graduation. Only offenders get full case records.

---

## 7. Client (Next.js)

```
client/
├── middleware.ts               # cookie-presence UX guard (real auth is FastAPI-side)
├── next.config.mjs             # /api/auth/* rewrite → FastAPI /auth/*
├── lib/auth.ts                 # Session type + cookie names (no JWT decoding)
├── lib/session.ts              # getSession() → FastAPI /auth/me
├── lib/permissions.ts          # canAct / canAccessRoute / visibleDocs / homePath
├── lib/api.ts                  # server fetch wrapper (forwards cookies)
├── app/
│   ├── page.tsx                # redirect by session
│   ├── login/page.tsx          # "Teruskan dengan MITS Account"
│   ├── login-pengawas/page.tsx # kiosk email+password, 15-min countdown
│   ├── dashboard/page.tsx      # role-aware queues + case table
│   ├── aduan/page.tsx          # B01 form (student picker: Tingkatan→Kelas→Murid)
│   ├── kad/page.tsx            # B03 form (≤5 mata), auto-logout timer
│   ├── kes/[id]/page.tsx       # stepper, Langkah Seterusnya, B02 multi-form, docs
│   ├── murid/page.tsx          # Senarai Murid (filters)
│   ├── murid/[id]/page.tsx     # student profile + Kad SPSM
│   ├── katalog/page.tsx        # offences + ladder
│   ├── pengawas-accounts/page.tsx  # pentadbir/super_admin only
│   └── api/proxy/[...path]/route.ts # forwards spsm_session/pw_session cookies
└── components/AppShell.tsx      # role-aware nav + client-side route guard
```

- Server components fetch FastAPI with the caller’s `spsm_session` cookie; role checks run through `permissions.ts` and are re-enforced by FastAPI.
- Print: the sample's templates ported as React print views (A4 CSS) — initial phase reuses the sample's template strings in a `lib/print.ts`, later server-side PDF.
- Pengawas pages: `Cache-Control: no-store`, countdown overlay, single-route surface (`/kad`).

---

## 8. Sample → Real Migration Map

| Sample file | Production home |
|---|---|
| `offences.js`, `spsm.js` | `server/src/server/seed.py` (+ `/offences`, `/spsm/ladder`) |
| `workflow.js` | `server/src/server/services/workflow.py` (state machine) |
| `store.js` | SQLAlchemy models + `cases_service.py` |
| `student-api.js` | `students_service.py` (proxy + cache + snapshots) |
| `app.js` (roles/router) | `middleware.ts` + `permissions.ts` + `dependencies.py` |
| `views/*` | `app/*` pages |
| `print/templates.js` | `lib/print.ts` (React print views) |
| `tests/run-tests.js` | pytest suites for workflow/state machine; ported expectations from `sample/tests/reports/` |

---

## 9. Build Phases

1. **Phase 1 — Auth:** MITS Account / Zitadel FastAPI-owned PKCE flow + server sessions + roles claim; pengawas local accounts + login + 15-min session + lockout; cookie-presence middleware.
2. **Phase 2 — Data:** Postgres schema (Alembic), students sync, offences/ladder seed, `/offences`, `/students`.
3. **Phase 3 — Cases:** cases CRUD + state machine + multi-B02 + events + ownership scoping.
4. **Phase 4 — UI:** dashboard, aduan, kad, kes detail, murid, katalog, print views.
5. **Phase 5 — Notifications:** Brevo email service + HTML/text templates + in-app notifications.
6. **Phase 6 — Pengawas hardening:** kiosk countdown, no-store, IP binding (optional), audit review.

---

## 10. Decisions Log

| # | Decision | Choice | Rationale |
|---|---|---|---|
| 1 | B06 signing authority | **pentadbir only** (+super_admin) | inherits pengetua role; disiplin prepares only |
| 2 | B03 access | **pengawas only** (+super_admin) | disiplin/pentadbir create cases directly |
| 3 | User management | **Zitadel console** for staff; small in-app page for pengawas accounts | avoids heavy Zitadel Admin API integration |
| 4 | Architecture doc | single `ARCHITECTURE.md` at root | single source of truth |
| 5 | Pengawas auth | **dual auth** — Zitadel for staff, local email+password for pengawas | public PCs, no MFA, SSO-session leakage risk |
| 6 | Pengawas session | **15-min absolute**, no refresh | shared/public computers |
| 7 | Student storage | hybrid: cache catalog + snapshot in cases | history survives transfers; teacher can search all students |
| 8 | B02 | multi-entry, tracked by filler | multiple officers can investigate one case |
| 9 | Status badge colours / prints | semantic status colours kept; official docs stay B/W | clarity + official forms |
| 10 | Staff role hierarchy | **pentadbir → ketua_guru_disiplin → guru_disiplin → guru_biasa** | one operational ladder; pentadbir remains the sole B06 signer |
| 11 | Staff session | **server-side `staff_sessions` row + HttpOnly cookie**, 12h TTL, revoked on logout | no Zitadel access token in a browser cookie; instant revocation |
| 12 | Transactional email | **Brevo HTTP API** with HTML + text templates | verified sender, delivery logs, no custom mail server |

### Open items

- Parent/guardian email addresses for B06/meeting notifications (B06 now captures an optional address; a field on the student data source is still preferred).
- Zitadel’s own password-reset/verification emails can be pointed at Brevo SMTP in the Zitadel console (`server/email.md`).
- Staff refresh tokens / silent refresh (the session is 12h; re-login after expiry).
- PDF generation strategy for official documents (client print views vs server-side PDF).
- Whether `guru_disiplin`/`ketua_guru_disiplin`/`pentadbir` need a dedicated B03 path later (decided: no).