"""Configuration loading for Deedy Watcher.

Config is assembled from two sources, in order of precedence:
1. Environment variables (loaded from a local .env if present).
2. ``config/accounts.yaml`` for the list of monitored accounts.

No secrets are ever logged. Missing X API credentials are tolerated: the app
falls back to fixture mode so dry-runs and tests still work.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

from .models import AccountConfig, AppConfig, NotificationMode, SourceKind

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ACCOUNTS_YAML = PROJECT_ROOT / "config" / "accounts.yaml"


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: str | None, default: int) -> int:
    try:
        return int(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


def load_accounts(path: Path | None = None) -> list[AccountConfig]:
    """Load monitored accounts from YAML. Returns [] if the file is missing."""
    path = path or DEFAULT_ACCOUNTS_YAML
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw_accounts = data.get("accounts", []) or []
    return [AccountConfig(**acct) for acct in raw_accounts]


def _resolve_source(env_source: str | None, has_token: bool) -> SourceKind:
    """Pick the source adapter.

    Explicit DEEDY_SOURCE wins. Otherwise use the official X API if a bearer
    token is present, else fall back to fixture mode so the app degrades
    gracefully instead of crashing.
    """
    if env_source in ("fixture", "x_api", "approved_provider"):
        return env_source  # type: ignore[return-value]
    return "x_api" if has_token else "fixture"


def load_config(
    env_file: str | os.PathLike[str] | None = None,
    accounts_path: Path | None = None,
    overrides: dict | None = None,
) -> AppConfig:
    """Build the AppConfig from environment + YAML, applying optional overrides."""
    if env_file is not None:
        load_dotenv(env_file)
    else:
        # Load the project-root .env explicitly so config does not depend on the
        # current working directory. No-op if the file is absent.
        load_dotenv(PROJECT_ROOT / ".env")

    bearer = os.getenv("X_BEARER_TOKEN") or None
    accounts = load_accounts(accounts_path)

    mode_raw = os.getenv("NOTIFICATION_MODE", "email").strip().lower()
    mode: NotificationMode = "console" if mode_raw == "console" else "email"

    config = AppConfig(
        source=_resolve_source(os.getenv("DEEDY_SOURCE"), bool(bearer)),
        default_handle=(os.getenv("DEFAULT_X_HANDLE", "deedydas") or "deedydas").lstrip("@"),
        accounts=accounts,
        x_bearer_token=bearer,
        notification_mode=mode,
        smtp_host=os.getenv("SMTP_HOST") or None,
        smtp_port=_as_int(os.getenv("SMTP_PORT"), 587),
        smtp_username=os.getenv("SMTP_USERNAME") or None,
        smtp_password=os.getenv("SMTP_PASSWORD") or None,
        email_from=os.getenv("EMAIL_FROM") or None,
        email_to=os.getenv("EMAIL_TO", "anish.lotake@utexas.edu") or "anish.lotake@utexas.edu",
        include_replies=_as_bool(os.getenv("INCLUDE_REPLIES"), False),
        include_reposts=_as_bool(os.getenv("INCLUDE_REPOSTS"), False),
        include_quotes=_as_bool(os.getenv("INCLUDE_QUOTES"), True),
        dry_run=_as_bool(os.getenv("DRY_RUN"), False),
        auto_send_email=_as_bool(os.getenv("AUTO_SEND_EMAIL"), True),
        review_before_send=_as_bool(os.getenv("REVIEW_BEFORE_SEND"), False),
        require_dedupe=_as_bool(os.getenv("REQUIRE_DEDUPE"), True),
        max_emails_per_run=_as_int(os.getenv("MAX_EMAILS_PER_RUN"), 5),
        max_emails_per_hour=_as_int(os.getenv("MAX_EMAILS_PER_HOUR"), 10),
        max_posts_fetched_per_run=_as_int(os.getenv("MAX_POSTS_FETCHED_PER_RUN"), 20),
        daily_audit_email=_as_bool(os.getenv("DAILY_AUDIT_EMAIL"), True),
        database_path=_parse_db_path(os.getenv("DATABASE_URL"), "deedy_monitor.sqlite3"),
    )

    if overrides:
        config = config.model_copy(update=overrides)
    return config


def _parse_db_path(database_url: str | None, default: str) -> str:
    """Accept either a bare path or a sqlite:/// URL."""
    if not database_url:
        return default
    if database_url.startswith("sqlite:///"):
        return database_url[len("sqlite:///") :]
    return database_url
