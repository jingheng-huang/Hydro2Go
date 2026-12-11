"""E-mail delivery (verification codes and job notices)."""

from __future__ import annotations

import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any


class EmailError(RuntimeError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


@dataclass
class EmailDeliveryResult:
    mode: str
    recipient: str
    subject: str
    sent: bool


def email_mode() -> str:
    return os.environ.get("HYDRO2GO_EMAIL_MODE", "dryrun").strip().lower() or "dryrun"


def sender_address() -> str:
    return os.environ.get("HYDRO2GO_EMAIL_FROM", "Hydro2Go <no-reply@localhost>").strip()


def _smtp_message(recipient: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = sender_address()
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    return message


PURPOSE_LABELS = {"register": "registration", "password_reset": "password reset"}


def send_verification_code(recipient: str, purpose: str, code: str, expires_in_seconds: int) -> EmailDeliveryResult:
    minutes = max(1, expires_in_seconds // 60)
    body = (
        f"Your Hydro2Go verification code is: {code}\n\n"
        f"Purpose: {PURPOSE_LABELS.get(purpose, purpose)}\n"
        f"Expires in: {minutes} minutes\n\n"
        "If you did not request this code, you can ignore this email.\n"
    )
    return send_email(recipient, "Hydro2Go verification code", body)


def send_email(recipient: str, subject: str, body: str) -> EmailDeliveryResult:
    mode = email_mode()
    if mode == "dryrun":
        return EmailDeliveryResult(mode=mode, recipient=recipient, subject=subject, sent=False)
    if mode != "smtp":
        raise EmailError("Unsupported HYDRO2GO_EMAIL_MODE.", {"mode": mode})

    host = os.environ.get("HYDRO2GO_SMTP_HOST", "").strip()
    port = int(os.environ.get("HYDRO2GO_SMTP_PORT", "587"))
    username = os.environ.get("HYDRO2GO_SMTP_USERNAME", "").strip()
    password = os.environ.get("HYDRO2GO_SMTP_PASSWORD", "")
    use_ssl = os.environ.get("HYDRO2GO_SMTP_USE_SSL", "false").strip().lower() in {"1", "true", "yes"}
    use_starttls = os.environ.get("HYDRO2GO_SMTP_USE_STARTTLS", "true").strip().lower() in {"1", "true", "yes"}
    timeout = int(os.environ.get("HYDRO2GO_SMTP_TIMEOUT_SECONDS", "30"))
    if not host:
        raise EmailError("HYDRO2GO_SMTP_HOST is required when HYDRO2GO_EMAIL_MODE=smtp.")
    message = _smtp_message(recipient, subject, body)
    try:
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context()) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=timeout) as smtp:
                if use_starttls:
                    smtp.starttls(context=ssl.create_default_context())
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
    except OSError as exc:
        raise EmailError("SMTP delivery failed.", {"host": host, "port": port, "error": str(exc)}) from exc
    except smtplib.SMTPException as exc:
        raise EmailError("SMTP delivery failed.", {"host": host, "port": port, "error": str(exc)}) from exc
    return EmailDeliveryResult(mode=mode, recipient=recipient, subject=subject, sent=True)

