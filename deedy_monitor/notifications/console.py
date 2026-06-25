"""Console fallback notifier.

Prints the notification to stdout instead of sending email. Used for dry-run
mode and whenever SMTP credentials are missing, so the pipeline always has a
safe place to deliver. Never sends real email.
"""

from __future__ import annotations

from rich.console import Console
from rich.panel import Panel

from ..models import AppConfig, DetectedPost, NotificationTarget
from .base import NotificationAdapter, NotificationResult

_console = Console()


class ConsoleNotifier(NotificationAdapter):
    """Renders notifications to the terminal."""

    channel = "console"

    def __init__(self, config: AppConfig, reason: str | None = None) -> None:
        super().__init__(config)
        self.reason = reason

    def send(self, post: DetectedPost, target: NotificationTarget) -> NotificationResult:
        subject = self.format_subject(post)
        body = self.format_body(post)
        if self.reason:
            _console.print(f"[bold yellow]WARNING - email fallback:[/bold yellow] {self.reason}")
        _console.print(
            Panel(body, title=subject, subtitle=f"-> {target.email_to}", expand=False)
        )
        detail = "printed to console"
        if self.reason:
            detail += f" (fallback: {self.reason})"
        return NotificationResult(sent=True, channel=self.channel, detail=detail)
