"""SMTP email notifier — the primary notification channel.

Sends an email immediately for a valid, unseen @deedydas post (the pipeline
already enforces dedupe health and spam guardrails). No per-email human approval
is required.

Two safety properties are preserved:
- First activation of real email sending is gated by ``DEEDY_EMAIL_ACTIVATED``
  (a one-time human approval, per the constitution) — this is NOT a per-email
  approval and never delays normal notifications once activated.
- The SMTP password is read from a ``SecretStr`` and is never logged, returned,
  or interpolated into any message/detail string.
"""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage

from ..models import AppConfig, DetectedPost, NotificationTarget
from .base import NotificationAdapter, NotificationResult


def email_activated() -> bool:
    """Whether first real-email activation has been approved by the human."""
    return os.getenv("DEEDY_EMAIL_ACTIVATED", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


class EmailNotifier(NotificationAdapter):
    """Sends notifications via SMTP."""

    channel = "email"

    def __init__(self, config: AppConfig) -> None:
        super().__init__(config)

    def _build_message(self, post: DetectedPost, target: NotificationTarget) -> EmailMessage:
        msg = EmailMessage()
        msg["Subject"] = self.format_subject(post)
        msg["From"] = target.email_from or self.config.email_from or self.config.smtp_username
        msg["To"] = target.email_to
        msg.set_content(self.format_body(post))
        return msg

    def send(self, post: DetectedPost, target: NotificationTarget) -> NotificationResult:
        # Defense in depth: never open a real connection before first activation,
        # even if this notifier is constructed directly.
        if not email_activated():
            return NotificationResult(
                sent=False,
                channel=self.channel,
                detail=(
                    "Real email is not activated. First activation requires human "
                    "approval; set DEEDY_EMAIL_ACTIVATED=true to enable. (No email sent.)"
                ),
            )

        message = self._build_message(post, target)
        password = (
            self.config.smtp_password.get_secret_value() if self.config.smtp_password else None
        )
        try:
            with smtplib.SMTP(self.config.smtp_host, self.config.smtp_port, timeout=15) as smtp:
                smtp.starttls()
                smtp.login(self.config.smtp_username, password)
                smtp.send_message(message)
        except Exception as exc:  # noqa: BLE001 - report, never crash the run
            # Note: the password is never part of `exc`; we still only surface the
            # exception type/message, which carries server text, not credentials.
            return NotificationResult(
                sent=False,
                channel=self.channel,
                detail=f"SMTP send failed ({type(exc).__name__}): {exc}",
            )
        return NotificationResult(
            sent=True, channel=self.channel, detail=f"email sent to {target.email_to}"
        )
