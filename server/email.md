# Email (Brevo)

SPSM sends transactional email through **Brevo** over HTTPS:

```text
POST https://api.brevo.com/v3/smtp/email
api-key: <BREVO_API_KEY>
```

## Configuration

```bash
BREVO_API_KEY=your-brevo-api-key
EMAIL_FROM=info@yourdomain.com          # must be a verified sender/domain in Brevo
EMAIL_FROM_NAME=MITS SPSM
EMAIL_ENABLED=true
DEV_EMAIL_RECIPIENTS=                   # optional: redirect all mail to one address
DISCIPLINE_NOTIFY_EMAILS=guru-disiplin@mits.edu.my
PARENT_NOTIFICATION_EMAIL=              # fallback if B06 has no parent email
APP_URL=http://localhost:3000
```

- If `EMAIL_ENABLED=false` or `BREVO_API_KEY` is empty, the service logs the
  message (mock mode) and does not call Brevo.
- `DEV_EMAIL_RECIPIENTS` sends every message to the first address, prefixes the
  subject with `[DEV → original]`, and adds a banner to the HTML. Use it during
  testing so real parents/teachers never receive test mail.
- `EMAIL_FROM` must be a verified sender or domain in Brevo. `info@elysiaa.com`
  is the current sender.

## Message parts

Every message has an HTML part and a plain-text part in
`server/app/templates/emails/`:

| Template | Trigger | Recipient |
|---|---|---|
| `case_created` | B01 complaint, B03 waiting, spot check | Discipline managers |
| `warning_decision` | `approveWarning` / `rejectWarning` | The reporting pengawas |
| `b06_issued` | `sign` (Pentadbir signs B06) | Parent/guardian |
| `parent_meeting` | `meeting` | Parent/guardian |

## Recipient resolution

- **Discipline managers:** `staff_users` rows whose cached `roles` intersect
  `MANAGER_ROLE_ORDER`. If the directory has no matching row yet, the fallback
  is `DISCIPLINE_NOTIFY_EMAILS`.
- **Reporting pengawas:** `case.reporter_sub` is `pengawas:<id>`; the service
  reads `pengawas_accounts.email`.
- **Parent/guardian:** `b06.emelIbuBapa` (the B06 form field), then
  `PARENT_NOTIFICATION_EMAIL`. If neither exists, the email is skipped and a
  warning is logged; the in-app notification is still recorded.

## Failure policy

Sends are best-effort. `cases_service` catches every email exception so a
Brevo outage never rolls back a case action. Brevo rejections and HTTP failures
are logged with the recipient and status; successful sends log the redirected
recipient when dev redirect is active.

## Zitadel's own emails (optional)

Brevo is the app's sender. Zitadel's hosted login still sends its own password
reset / verification / OTP emails unless the Zitadel instance is configured
with a Brevo SMTP relay. If that is wanted, set in the Zitadel console:

```text
SMTP host: smtp-relay.brevo.com
Port: 587 (STARTTLS)
Username: <Brevo SMTP login>
Password: <Brevo SMTP key, not the API key>
Sender: info@elysiaa.com
```

This is a console configuration, not app code.
