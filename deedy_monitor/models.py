"""Typed domain models for the Deedy Watcher system.

All data crossing layer boundaries (source -> dedupe -> classify -> notify ->
audit) is represented by one of these pydantic models so the pipeline stays
strongly typed and testable.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr

PostType = Literal["original", "reply", "repost", "quote", "unknown"]
# "unclassified" is used only when classification fails — it never blocks sending.
SignalLevel = Literal["high", "normal", "low", "unclassified"]
TopicTag = Literal[
    "ai",
    "startups",
    "venture_capital",
    "career",
    "immigration",
    "india",
    "tech",
    "personal",
    "other",
]
NotificationMode = Literal["email", "console"]
SourceKind = Literal["fixture", "x_api", "approved_provider"]


class AccountConfig(BaseModel):
    """A single monitored account and its per-account policy."""

    handle: str
    display_name: str | None = None
    platform: str = "x"
    author_id: str | None = None
    include_replies: bool = False
    include_reposts: bool = False
    include_quotes: bool = True
    notify_all_original_posts: bool = True
    classify: bool = True
    auto_send_email: bool = True
    email_to: str = "anish.lotake@utexas.edu"

    @property
    def profile_url(self) -> str:
        return f"https://x.com/{self.handle}"


class DetectedPost(BaseModel):
    """A normalized post detected from any source adapter."""

    source: SourceKind
    account_handle: str
    author_id: str | None = None
    post_id: str
    text: str
    url: str
    created_at: datetime
    post_type: PostType = "original"
    tags: list[TopicTag] = Field(default_factory=list)
    signal: SignalLevel = "normal"
    why_it_matters: str | None = None
    public_metrics: dict[str, Any] = Field(default_factory=dict)
    entities: dict[str, Any] = Field(default_factory=dict)
    raw_payload_hash: str
    raw_payload_json: dict[str, Any] = Field(default_factory=dict)

    @property
    def dedupe_key(self) -> str:
        """Primary dedupe key: source + post_id."""
        return f"{self.source}:{self.post_id}"


class ClassificationResult(BaseModel):
    """Output of the classification layer for a single post."""

    post_id: str
    tags: list[TopicTag] = Field(default_factory=list)
    signal: SignalLevel = "normal"
    why_it_matters: str | None = None
    method: Literal["deterministic", "llm"] = "deterministic"


class NotificationTarget(BaseModel):
    """Where and how a notification should be delivered."""

    mode: NotificationMode = "email"
    email_to: str = "anish.lotake@utexas.edu"
    email_from: str | None = None


class SourceResult(BaseModel):
    """Result of one fetch from a source adapter."""

    source: SourceKind
    account_handle: str
    posts: list[DetectedPost] = Field(default_factory=list)
    ok: bool = True
    error: str | None = None
    rate_limited: bool = False
    fetched_count: int = 0

    @classmethod
    def failure(cls, source: SourceKind, account_handle: str, error: str) -> SourceResult:
        return cls(source=source, account_handle=account_handle, ok=False, error=error)


class AppConfig(BaseModel):
    """Top-level application configuration, assembled from env + YAML."""

    # Source / account
    source: SourceKind = "fixture"
    default_handle: str = "deedydas"
    accounts: list[AccountConfig] = Field(default_factory=list)

    # X API
    x_bearer_token: str | None = None

    # Notification
    notification_mode: NotificationMode = "email"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    # SecretStr so the password never appears in logs, reprs, or model dumps.
    smtp_password: SecretStr | None = None
    email_from: str | None = None
    email_to: str = "anish.lotake@utexas.edu"

    # Behavior toggles
    include_replies: bool = False
    include_reposts: bool = False
    include_quotes: bool = True
    dry_run: bool = False

    # Human-over-the-loop policy
    auto_send_email: bool = True
    review_before_send: bool = False
    require_dedupe: bool = True

    # Spam guardrails
    max_emails_per_run: int = 5
    max_emails_per_hour: int = 10
    max_posts_fetched_per_run: int = 20
    daily_audit_email: bool = True

    # Storage
    database_path: str = "deedy_monitor.sqlite3"

    def account_for(self, handle: str | None = None) -> AccountConfig:
        """Return the matching AccountConfig, or a default for the handle."""
        target = (handle or self.default_handle).lstrip("@")
        for acct in self.accounts:
            if acct.handle.lstrip("@").lower() == target.lower():
                return acct
        return AccountConfig(
            handle=target,
            include_replies=self.include_replies,
            include_reposts=self.include_reposts,
            include_quotes=self.include_quotes,
            auto_send_email=self.auto_send_email,
            email_to=self.email_to,
        )


class AuditRun(BaseModel):
    """A single run record for the oversight/audit layer."""

    run_id: str
    started_at: datetime
    finished_at: datetime | None = None
    source: SourceKind
    account_handle: str
    dry_run: bool = False
    posts_fetched: int = 0
    new_posts: int = 0
    duplicates_skipped: int = 0
    emails_sent: int = 0
    errors: list[str] = Field(default_factory=list)
    rate_limit_warnings: list[str] = Field(default_factory=list)
    config_changes: list[str] = Field(default_factory=list)
    suspicious_events: list[str] = Field(default_factory=list)
    anomaly_flags: list[str] = Field(default_factory=list)
    notes: str | None = None
