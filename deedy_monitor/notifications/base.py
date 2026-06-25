"""Notification adapter interface and shared message formatting."""

from __future__ import annotations

from abc import ABC, abstractmethod

from pydantic import BaseModel

from ..models import AppConfig, DetectedPost, NotificationTarget


class NotificationResult(BaseModel):
    """Outcome of a single notification attempt."""

    sent: bool
    channel: str
    detail: str | None = None


class NotificationAdapter(ABC):
    """Abstract base for notification channels."""

    channel: str = "base"

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    @abstractmethod
    def send(self, post: DetectedPost, target: NotificationTarget) -> NotificationResult:
        """Deliver a notification for ``post`` to ``target``."""
        raise NotImplementedError

    #: Max characters shown in the post text preview.
    PREVIEW_CHARS = 280

    @staticmethod
    def format_tags(post: DetectedPost) -> str:
        return ", ".join(post.tags) if post.tags else "general"

    @classmethod
    def format_preview(cls, post: DetectedPost) -> str:
        text = post.text.strip()
        if len(text) <= cls.PREVIEW_CHARS:
            return text
        return text[: cls.PREVIEW_CHARS - 3].rstrip() + "..."

    @classmethod
    def format_subject(cls, post: DetectedPost) -> str:
        """Subject: ``New @deedydas post: {tags} — {signal} signal``."""
        return f"New @{post.account_handle} post: {cls.format_tags(post)} — {post.signal} signal"

    @classmethod
    def format_body(cls, post: DetectedPost) -> str:
        lines = [
            f"New post from @{post.account_handle}",
            "-" * 48,
            cls.format_preview(post),
            "",
        ]
        # Why-it-matters is highlighted for high-signal posts.
        if post.signal == "high" and post.why_it_matters:
            lines.append(f"** Why it matters (HIGH SIGNAL): {post.why_it_matters}")
            lines.append("")
        elif post.why_it_matters:
            lines.append(f"Why it matters: {post.why_it_matters}")
            lines.append("")
        lines.extend(
            [
                f"URL:     {post.url}",
                f"Created: {post.created_at.isoformat()}",
                f"Type:    {post.post_type}",
                f"Tags:    {cls.format_tags(post)}",
                f"Signal:  {post.signal}",
            ]
        )
        return "\n".join(lines) + "\n"
