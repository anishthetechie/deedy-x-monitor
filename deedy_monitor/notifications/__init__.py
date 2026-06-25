"""Notification adapters: email (primary) and console (fallback)."""

from __future__ import annotations

from ..models import AppConfig
from .base import NotificationAdapter, NotificationResult
from .console import ConsoleNotifier
from .email_smtp import EmailNotifier, email_activated


def build_notifier(config: AppConfig, force_console: bool = False) -> NotificationAdapter:
    """Pick a notifier. Email is the primary channel.

    Falls back to the console notifier (with a clear warning) when:
    - dry-run / console mode is requested,
    - SMTP credentials are incomplete, or
    - real email has not been activated yet (first-activation approval pending).

    This guarantees the user always sees an alert and that normal notifications
    are never delayed by a per-email approval step.
    """
    if force_console or config.notification_mode == "console":
        return ConsoleNotifier(config)

    smtp_ready = all([config.smtp_host, config.smtp_username, config.smtp_password])
    if not smtp_ready:
        return ConsoleNotifier(
            config,
            reason=(
                "SMTP not configured - set SMTP_HOST, SMTP_USERNAME and SMTP_PASSWORD "
                "in .env to enable email"
            ),
        )
    if not email_activated():
        return ConsoleNotifier(
            config,
            reason=(
                "email is configured but not yet activated - set "
                "DEEDY_EMAIL_ACTIVATED=true after approval to start sending real email"
            ),
        )
    return EmailNotifier(config)


__all__ = [
    "NotificationAdapter",
    "NotificationResult",
    "ConsoleNotifier",
    "EmailNotifier",
    "build_notifier",
]
