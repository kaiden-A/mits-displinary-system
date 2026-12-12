"""Outbound email for SPSM through Brevo.

Provider: Brevo over HTTPS. Every message has an HTML part and a plain-text
part rendered from the templates in ``server/app/templates/emails``. Sends are
best-effort: a provider failure is logged and never rolls back a case action.
"""

from __future__ import annotations

import logging
import re
from html import escape
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Case, PengawasAccount, StaffUser
from ..roles import MANAGER_ROLE_ORDER
from ..templating import render_template, render_text

BREVO_URL = "https://api.brevo.com/v3/smtp/email"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

log = logging.getLogger(__name__)


class EmailError(RuntimeError):
    pass


def _parse_from(raw: str) -> tuple[str, str]:
    """EMAIL_FROM is either 'Name <email@x>' or 'email@x'."""
    raw = (raw or "").strip()
    if "<" in raw and raw.endswith(">"):
        name, _, address = raw.partition("<")
        return name.strip().strip('"'), address[:-1].strip()
    return settings.email_from_name.strip(), raw


def _valid_email(value: str | None) -> bool:
    return bool(value and EMAIL_RE.match(value.strip()))


def _dev_recipient() -> str | None:
    recipients = settings.dev_email_recipient_list
    return recipients[0] if recipients else None


def _with_dev_banner(html: str, original_to: str, actual_to: str) -> str:
    banner = (
        '<div style="margin:0 0 16px;padding:10px 14px;border:1px solid #f0c36d;'
        'border-radius:10px;background:#fff7e0;color:#7a4a00;font-family:Arial,'
        'sans-serif;font-size:12px;line-height:1.5;">'
        "<strong>E-MEL DEV</strong> — asalnya kepada "
        f"<strong>{escape(original_to)}</strong>; dihantar kepada "
        f"<strong>{escape(actual_to)}</strong>."
        "</div>"
    )
    body_start = html.lower().find("<body")
    if body_start == -1:
        return banner + html
    body_end = html.find(">", body_start)
    if body_end == -1:
        return banner + html
    return html[: body_end + 1] + banner + html[body_end + 1 :]


def send_email(
    to_email: str,
    subject: str,
    html_content: str,
    text_content: str | None = None,
    *,
    to_name: str | None = None,
    tags: list[str] | None = None,
) -> bool:
    """Send one message through Brevo. Returns True only when Brevo accepts it."""
    to_email = (to_email or "").strip()
    if not _valid_email(to_email):
        log.warning("[email] skipped invalid recipient: %r", to_email)
        return False

    dev_to = _dev_recipient()
    actual_to = dev_to or to_email
    subject_out = f"[DEV → {to_email}] {subject}" if dev_to else subject
    html_out = (
        _with_dev_banner(html_content, to_email, actual_to) if dev_to else html_content
    )

    if not settings.email_enabled or not settings.brevo_api_key:
        log.info(
            "[email mock] to=%s original=%s subject=%r\n%s",
            actual_to,
            to_email,
            subject_out,
            text_content or "",
        )
        return False

    sender_name, sender_email = _parse_from(settings.email_from)
    if not _valid_email(sender_email):
        log.warning("[email] EMAIL_FROM is not a valid sender address: %r", sender_email)
        return False
    sender: dict[str, str] = {"email": sender_email}
    if sender_name:
        sender["name"] = sender_name

    recipient: dict[str, str] = {"email": actual_to}
    if to_name:
        recipient["name"] = to_name

    payload: dict[str, Any] = {
        "sender": sender,
        "to": [recipient],
        "subject": subject_out,
        "htmlContent": html_out,
    }
    if text_content:
        payload["textContent"] = text_content
    if tags:
        payload["tags"] = tags

    try:
        response = httpx.post(
            BREVO_URL,
            headers={
                "api-key": settings.brevo_api_key,
                "accept": "application/json",
                "content-type": "application/json",
            },
            json=payload,
            timeout=15,
        )
    except httpx.HTTPError as exc:
        log.warning("[email] Brevo request failed for %s: %s", actual_to, exc)
        return False

    if response.status_code >= 400:
        log.warning(
            "[email] Brevo rejected %s (%s): %s",
            actual_to,
            response.status_code,
            response.text[:300],
        )
        return False

    log.info(
        "[email] sent to %s (original=%s, redirected=%s, subject=%r)",
        actual_to,
        to_email,
        bool(dev_to),
        subject_out,
    )
    return True


def _case_context(case: Case) -> dict[str, Any]:
    snapshot = case.student_snapshot or {}
    base = settings.app_url.rstrip("/")
    return {
        "app_name": "SPSM · MITS",
        "case_id": f"K-{case.seq}",
        "case_url": f"{base}/kes/{case.id}",
        "student_name": snapshot.get("name", ""),
        "student_class": snapshot.get("kelas_label", ""),
        "points": case.points,
        "status": case.status,
        "reporter_name": case.reporter_name,
        "source": case.source,
        "level": "Terakhir" if case.points >= 31 else (case.warning_level or "Pertama"),
    }


def _staff_emails(db: Session, roles: tuple[str, ...]) -> list[str]:
    rows = list(db.scalars(select(StaffUser)))
    emails = {
        row.email
        for row in rows
        if row.email and set(row.roles or []).intersection(roles)
    }
    if not emails:
        emails = set(settings.discipline_notify_email_list)
    return sorted(email for email in emails if _valid_email(email))


def _reporter_email(db: Session, case: Case) -> str | None:
    sub = case.reporter_sub or ""
    if sub.startswith("pengawas:"):
        try:
            account_id = int(sub.removeprefix("pengawas:"))
        except ValueError:
            return None
        account = db.get(PengawasAccount, account_id)
        return account.email if account and account.active else None
    user = db.get(StaffUser, sub)
    return user.email if user else None


def _parent_email(case: Case) -> str | None:
    for doc in getattr(case, "docs", []) or []:
        if doc.doc_code == "b06" and isinstance(doc.data, dict):
            value = (
                doc.data.get("emelIbuBapa")
                or doc.data.get("emelPenjaga")
                or doc.data.get("emailIbuBapa")
            )
            if value:
                return str(value).strip()
    fallback = settings.parent_notification_email.strip()
    return fallback or None


def _doc_data(case: Case, code: str) -> dict[str, Any]:
    for doc in getattr(case, "docs", []) or []:
        if doc.doc_code == code and isinstance(doc.data, dict):
            return doc.data
    return {}


def notify_case_created(db: Session, case: Case, origin: str) -> None:
    """Email discipline managers when a B01/B03/spot-check case is created."""
    recipients = _staff_emails(db, MANAGER_ROLE_ORDER)
    if not recipients:
        log.warning("[email] no discipline recipients for %s", case.seq)
        return

    if origin == "COMPLAINT":
        subject = f"SPSM: Aduan B01 baharu K-{case.seq}"
        origin_label = "Aduan guru (B01)"
        tag = "case-created-b01"
    elif origin == "PREFECT_WARNING":
        subject = f"SPSM: Kad Peringatan B03 menunggu semakan K-{case.seq}"
        origin_label = "Kad Peringatan pengawas (B03)"
        tag = "case-created-b03"
    else:
        subject = f"SPSM: Kes spot check baharu K-{case.seq}"
        origin_label = "Spot check"
        tag = "case-created-spot-check"

    context = {**_case_context(case), "origin_label": origin_label}
    html = render_template("emails/case_created.html", **context)
    text = render_text("emails/case_created.txt", **context)

    for email in recipients:
        send_email(email, subject, html, text, tags=[tag])


def notify_transition(db: Session, case: Case, action: str) -> None:
    """Email the next human affected by a workflow transition."""
    context = _case_context(case)

    if action in {"approveWarning", "rejectWarning"}:
        recipient = _reporter_email(db, case)
        if not recipient:
            log.warning("[email] no reporter email for %s", case.seq)
            return
        approved = action == "approveWarning"
        subject = (
            f"SPSM: Kad Peringatan B03 disahkan K-{case.seq}"
            if approved
            else f"SPSM: Kad Peringatan B03 ditolak K-{case.seq}"
        )
        context["approved"] = approved
        html = render_template("emails/warning_decision.html", **context)
        text = render_text("emails/warning_decision.txt", **context)
        send_email(
            recipient,
            subject,
            html,
            text,
            tags=["warning-approved" if approved else "warning-rejected"],
        )
        return

    if action == "sign":
        recipient = _parent_email(case)
        if not recipient:
            log.warning("[email] no parent email for B06 on case %s", case.seq)
            return
        b06 = _doc_data(case, "b06")
        context["meeting_date"] = str(b06.get("tarikhJumpa") or "")
        context["meeting_time"] = str(b06.get("masaJumpa") or "")
        subject = f"SPSM: Surat Pemberitahuan / Amaran (B06) K-{case.seq}"
        html = render_template("emails/b06_issued.html", **context)
        text = render_text("emails/b06_issued.txt", **context)
        send_email(recipient, subject, html, text, tags=["b06-issued"])
        return

    if action == "meeting":
        recipient = _parent_email(case)
        if not recipient:
            log.warning("[email] no parent email for meeting on case %s", case.seq)
            return
        meeting = case.meeting or {}
        context["meeting_date"] = str(meeting.get("tarikh") or "")
        context["meeting_time"] = str(meeting.get("masa") or "")
        context["meeting_place"] = str(meeting.get("tempat") or "Pejabat sekolah")
        subject = f"SPSM: Panggilan pertemuan ibu bapa / penjaga K-{case.seq}"
        html = render_template("emails/parent_meeting.html", **context)
        text = render_text("emails/parent_meeting.txt", **context)
        send_email(recipient, subject, html, text, tags=["parent-meeting"])
