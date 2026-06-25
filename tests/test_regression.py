"""End-to-end regression scenarios.

One named test per required behavior, exercised through the real pipeline with a
temp SQLite DB. These guard the constitution's hard rules against regressions:
no duplicate emails, immediate send for valid new posts, reply/repost exclusion,
quote inclusion, graceful degradation (missing token / SMTP), approval-gated
config changes, spam guardrails, and audit logging.
"""

from __future__ import annotations

import json

import pytest

from deedy_monitor.audit import AuditLog
from deedy_monitor.models import AccountConfig, AppConfig
from deedy_monitor.notifications import build_notifier
from deedy_monitor.notifications.console import ConsoleNotifier
from deedy_monitor.pipeline import RunOptions, run_check
from deedy_monitor.sources import build_source
from deedy_monitor.state import DedupeStore


def _live_config(tmp_db, **overrides) -> AppConfig:
    """A real (non-dry) run using the console channel, so sends and state advance."""
    base = {
        "source": "fixture",
        "default_handle": "deedydas",
        "accounts": [AccountConfig(handle="deedydas")],
        "notification_mode": "console",
        "dry_run": False,
        "database_path": tmp_db,
    }
    base.update(overrides)
    return AppConfig(**base)


@pytest.fixture
def typed_fixture(tmp_path, monkeypatch):
    """Point the fixture source at a JSON file with one of each post type."""
    data = {
        "account_handle": "deedydas",
        "author_id": "1",
        "posts": [
            {"post_id": "100", "text": "Original post about AI agents",
             "created_at": "2026-06-23T10:00:00Z", "post_type": "original"},
            {"post_id": "101", "text": "@someone a casual reply",
             "created_at": "2026-06-23T10:01:00Z", "post_type": "reply"},
            {"post_id": "102", "text": "RT a repost of someone else",
             "created_at": "2026-06-23T10:02:00Z", "post_type": "repost"},
            {"post_id": "103", "text": "Quoting with my take on startups",
             "created_at": "2026-06-23T10:03:00Z", "post_type": "quote"},
        ],
    }
    path = tmp_path / "typed_fixture.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr("deedy_monitor.sources.fixture.DEFAULT_FIXTURE", path)
    return path


def _notified_types(report) -> set[str]:
    return {p.post_type for p in report.notified_posts}


# 1. No duplicate email ------------------------------------------------------


def test_no_duplicate_email(tmp_db):
    config, store, audit = _live_config(tmp_db), DedupeStore(tmp_db), AuditLog(tmp_db)
    first = run_check(config, RunOptions(once=True), store=store, audit=audit)
    second = run_check(config, RunOptions(once=True), store=store, audit=audit)
    assert first.run.emails_sent == 3
    assert second.run.emails_sent == 0  # already notified -> never twice


# 2. New @deedydas post sends immediately ------------------------------------


def test_new_post_sends_immediately(tmp_db):
    config = _live_config(tmp_db)
    report = run_check(
        config, RunOptions(once=True), store=DedupeStore(tmp_db), audit=AuditLog(tmp_db)
    )
    assert report.run.emails_sent == 3
    assert report.config_change_pending is False  # no per-email approval


# 3-5. Type policy: reply/repost excluded, quote/original included ------------


def test_reply_excluded_by_default(tmp_db, typed_fixture):
    report = run_check(_live_config(tmp_db), RunOptions(), store=DedupeStore(tmp_db),
                       audit=AuditLog(tmp_db))
    assert "reply" not in _notified_types(report)


def test_repost_excluded_by_default(tmp_db, typed_fixture):
    report = run_check(_live_config(tmp_db), RunOptions(), store=DedupeStore(tmp_db),
                       audit=AuditLog(tmp_db))
    assert "repost" not in _notified_types(report)


def test_quote_included_by_default(tmp_db, typed_fixture):
    report = run_check(_live_config(tmp_db), RunOptions(), store=DedupeStore(tmp_db),
                       audit=AuditLog(tmp_db))
    types = _notified_types(report)
    assert "quote" in types
    assert "original" in types


# 6. Missing X token handled gracefully --------------------------------------


def test_missing_x_token_handled_gracefully(tmp_db):
    config = _live_config(tmp_db, source="x_api", x_bearer_token=None)
    account = config.account_for()
    result = build_source(config).fetch_latest(account)
    assert result.ok is False
    assert "X_BEARER_TOKEN" in (result.error or "")
    # The pipeline must not crash; it records the error and sends nothing.
    report = run_check(config, RunOptions(), store=DedupeStore(tmp_db), audit=AuditLog(tmp_db))
    assert report.run.emails_sent == 0
    assert report.run.errors


# 7. Missing SMTP falls back to console --------------------------------------


def test_missing_smtp_falls_back_to_console():
    config = AppConfig(notification_mode="email")  # no SMTP creds
    notifier = build_notifier(config)
    assert isinstance(notifier, ConsoleNotifier)
    assert "SMTP not configured" in (notifier.reason or "")


# 8. Config change requires approval -----------------------------------------


def test_config_change_requires_approval(tmp_db):
    store, audit = DedupeStore(tmp_db), AuditLog(tmp_db)
    run_check(_live_config(tmp_db), RunOptions(), store=store, audit=audit)  # baseline
    changed = _live_config(tmp_db, email_to="someone-else@example.com")
    report = run_check(changed, RunOptions(), store=store, audit=audit)
    assert report.config_change_pending is True
    assert report.run.emails_sent == 0
    assert "config_change_requires_approval" in report.run.anomaly_flags


# 9. Guardrail violation suppresses extra emails -----------------------------


def test_guardrail_suppresses_extra_emails(tmp_db):
    config = _live_config(tmp_db, max_emails_per_run=2)
    report = run_check(config, RunOptions(), store=DedupeStore(tmp_db), audit=AuditLog(tmp_db))
    assert report.run.emails_sent == 2  # 3 candidates, 1 suppressed
    assert report.guardrail_triggered is True
    assert "too_many_emails_in_run" in report.run.anomaly_flags


# 10. Audit log written ------------------------------------------------------


def test_audit_log_written(tmp_db):
    audit = AuditLog(tmp_db)
    run_check(_live_config(tmp_db), RunOptions(), store=DedupeStore(tmp_db), audit=audit)
    latest = audit.latest()
    assert latest is not None
    assert latest.run_id and latest.started_at and latest.finished_at
    assert latest.account_handle == "deedydas"
    assert latest.emails_sent == 3
    for field_name in ("posts_fetched", "new_posts", "duplicates_skipped",
                       "errors", "rate_limit_warnings", "anomaly_flags"):
        assert hasattr(latest, field_name)
