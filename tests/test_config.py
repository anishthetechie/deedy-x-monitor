"""Tests for configuration loading and source resolution.

The most important behavior here is the compliance/"fail gracefully" hard rule:
when no X bearer token is configured, the app must fall back to the fixture
source rather than crashing or silently selecting the live API.
"""

from __future__ import annotations

import pytest

from deedy_monitor.config import (
    _as_bool,
    _as_int,
    _parse_db_path,
    _resolve_source,
    load_accounts,
    load_config,
)


def _no_env(monkeypatch):
    """Clear every env var load_config reads, for deterministic tests."""
    for key in [
        "X_BEARER_TOKEN", "DEEDY_SOURCE", "DEFAULT_X_HANDLE", "NOTIFICATION_MODE",
        "SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "EMAIL_FROM",
        "EMAIL_TO", "INCLUDE_REPLIES", "INCLUDE_REPOSTS", "INCLUDE_QUOTES", "DRY_RUN",
        "AUTO_SEND_EMAIL", "REVIEW_BEFORE_SEND", "REQUIRE_DEDUPE", "MAX_EMAILS_PER_RUN",
        "MAX_EMAILS_PER_HOUR", "MAX_POSTS_FETCHED_PER_RUN", "DAILY_AUDIT_EMAIL",
        "DATABASE_URL",
    ]:
        monkeypatch.delenv(key, raising=False)


# --- source resolution (compliance hard rule) -------------------------------


def test_resolve_source_falls_back_to_fixture_without_token():
    assert _resolve_source(None, has_token=False) == "fixture"


def test_resolve_source_uses_x_api_with_token():
    assert _resolve_source(None, has_token=True) == "x_api"


def test_resolve_source_explicit_env_wins_over_token_heuristic():
    assert _resolve_source("fixture", has_token=True) == "fixture"
    assert _resolve_source("x_api", has_token=False) == "x_api"
    assert _resolve_source("approved_provider", has_token=False) == "approved_provider"


def test_resolve_source_ignores_invalid_env():
    assert _resolve_source("garbage", has_token=False) == "fixture"
    assert _resolve_source("garbage", has_token=True) == "x_api"


# --- load_config integration ------------------------------------------------


def test_load_config_falls_back_to_fixture_without_token(monkeypatch, tmp_path):
    _no_env(monkeypatch)
    cfg = load_config(env_file=str(tmp_path / "absent.env"), accounts_path=tmp_path / "no.yaml")
    assert cfg.source == "fixture"
    assert cfg.x_bearer_token is None
    assert cfg.notification_mode == "email"  # default channel
    assert cfg.email_to == "anish.lotake@utexas.edu"  # default recipient


def test_load_config_selects_x_api_with_token(monkeypatch, tmp_path):
    _no_env(monkeypatch)
    monkeypatch.setenv("X_BEARER_TOKEN", "secret-token")
    cfg = load_config(env_file=str(tmp_path / "absent.env"), accounts_path=tmp_path / "no.yaml")
    assert cfg.source == "x_api"
    assert cfg.x_bearer_token == "secret-token"


def test_load_config_empty_email_to_uses_default(monkeypatch, tmp_path):
    _no_env(monkeypatch)
    monkeypatch.setenv("EMAIL_TO", "")  # set-but-empty must not blank the recipient
    cfg = load_config(env_file=str(tmp_path / "absent.env"), accounts_path=tmp_path / "no.yaml")
    assert cfg.email_to == "anish.lotake@utexas.edu"


def test_load_config_console_mode_and_overrides(monkeypatch, tmp_path):
    _no_env(monkeypatch)
    monkeypatch.setenv("NOTIFICATION_MODE", "console")
    cfg = load_config(
        env_file=str(tmp_path / "absent.env"),
        accounts_path=tmp_path / "no.yaml",
        overrides={"dry_run": True},
    )
    assert cfg.notification_mode == "console"
    assert cfg.dry_run is True


# --- helpers ----------------------------------------------------------------


@pytest.mark.parametrize(
    "value, expected",
    [("true", True), ("1", True), ("yes", True), ("on", True), ("false", False), ("0", False)],
)
def test_as_bool_parsing(value, expected):
    assert _as_bool(value, default=False) is expected


def test_as_bool_default_on_empty_or_none():
    assert _as_bool("", default=True) is True
    assert _as_bool(None, default=False) is False


def test_as_int_parsing_and_defaults():
    assert _as_int("5", 1) == 5
    assert _as_int("", 3) == 3
    assert _as_int(None, 3) == 3
    assert _as_int("not-a-number", 7) == 7


def test_parse_db_path_forms():
    assert _parse_db_path("sqlite:///rel.sqlite3", "d") == "rel.sqlite3"
    assert _parse_db_path("sqlite:////abs/db.sqlite3", "d") == "/abs/db.sqlite3"
    assert _parse_db_path("/plain/path.db", "d") == "/plain/path.db"
    assert _parse_db_path(None, "fallback") == "fallback"
    assert _parse_db_path("", "fallback") == "fallback"


def test_load_accounts_missing_returns_empty(tmp_path):
    assert load_accounts(tmp_path / "nope.yaml") == []


def test_load_accounts_reads_yaml(tmp_path):
    path = tmp_path / "accounts.yaml"
    path.write_text("accounts:\n  - handle: deedydas\n    display_name: Deedy\n", encoding="utf-8")
    accounts = load_accounts(path)
    assert len(accounts) == 1
    assert accounts[0].handle == "deedydas"
    assert accounts[0].display_name == "Deedy"
