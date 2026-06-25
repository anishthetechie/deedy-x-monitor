"""Tests for audit logging, the policy-approval gate, and anomaly detection."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from deedy_monitor.audit import AuditLog
from deedy_monitor.models import AccountConfig, AppConfig
from deedy_monitor.oversight import (
    detect_history_anomalies,
    evaluate_policy,
    policy_fingerprint,
    sensitive_policy,
)
from deedy_monitor.pipeline import RunOptions, run_check
from deedy_monitor.state import DedupeStore


def _config(tmp_db, **overrides) -> AppConfig:
    base = {
        "source": "fixture",
        "default_handle": "deedydas",
        "accounts": [AccountConfig(handle="deedydas")],
        "notification_mode": "console",
        "database_path": tmp_db,
    }
    base.update(overrides)
    return AppConfig(**base)


# --- normal operation --------------------------------------------------------


def test_normal_new_posts_send_immediately(tmp_db):
    config = _config(tmp_db, dry_run=False)  # console "send", real run
    store, audit = DedupeStore(tmp_db), AuditLog(tmp_db)
    report = run_check(config, RunOptions(once=True), store=store, audit=audit)
    assert report.run.emails_sent == 3  # immediate, no per-email approval
    assert report.config_change_pending is False
    assert "config_change_requires_approval" not in report.run.anomaly_flags


def test_audit_log_written_every_run(tmp_db):
    config = _config(tmp_db, dry_run=False)
    audit = AuditLog(tmp_db)
    run_check(config, RunOptions(once=True), store=DedupeStore(tmp_db), audit=audit)
    latest = audit.latest()
    assert latest is not None
    assert latest.run_id
    assert latest.started_at and latest.finished_at
    assert latest.account_handle == "deedydas"
    assert latest.posts_fetched > 0
    assert latest.new_posts == 3
    assert latest.emails_sent == 3
    # All required audit fields exist on the record.
    for field_name in [
        "duplicates_skipped", "errors", "rate_limit_warnings", "anomaly_flags",
    ]:
        assert hasattr(latest, field_name)


# --- policy approval ---------------------------------------------------------


def test_policy_bootstrap_then_stable(tmp_db):
    config = _config(tmp_db)
    store = DedupeStore(tmp_db)
    first = evaluate_policy(config, store)
    assert first.approved and first.bootstrap
    # Same config -> approved, no change.
    second = evaluate_policy(config, store)
    assert second.approved and not second.requires_approval


def test_policy_change_requires_approval(tmp_db):
    store = DedupeStore(tmp_db)
    evaluate_policy(_config(tmp_db), store)  # establish baseline

    changed = _config(tmp_db, email_to="someone-else@example.com")
    decision = evaluate_policy(changed, store)
    assert decision.requires_approval is True
    assert any("EMAIL_TO" in c for c in decision.changes)


def test_policy_approve_records_new_baseline(tmp_db):
    store = DedupeStore(tmp_db)
    evaluate_policy(_config(tmp_db), store)
    changed = _config(tmp_db, max_emails_per_run=99)

    assert evaluate_policy(changed, store).requires_approval is True
    approved = evaluate_policy(changed, store, approve=True)
    assert approved.approved and not approved.requires_approval
    # Now the changed config is the baseline.
    assert evaluate_policy(changed, store).requires_approval is False


def test_pipeline_blocks_on_config_change(tmp_db):
    store, audit = DedupeStore(tmp_db), AuditLog(tmp_db)
    # Run 1 establishes the approved baseline and sends.
    run_check(_config(tmp_db, dry_run=False), RunOptions(), store=store, audit=audit)

    # Run 2 changes EMAIL_TO -> blocked, nothing sent.
    changed = _config(tmp_db, dry_run=False, email_to="new@example.com")
    report = run_check(changed, RunOptions(), store=store, audit=audit)
    assert report.config_change_pending is True
    assert report.run.emails_sent == 0
    assert "config_change_requires_approval" in report.run.anomaly_flags
    assert audit.latest().config_changes  # change recorded in audit


def test_pipeline_proceeds_after_approval(tmp_db):
    store, audit = DedupeStore(tmp_db), AuditLog(tmp_db)
    run_check(_config(tmp_db, dry_run=False), RunOptions(), store=store, audit=audit)
    changed = _config(tmp_db, dry_run=False, email_to="new@example.com")

    blocked = run_check(changed, RunOptions(), store=store, audit=audit)
    assert blocked.config_change_pending is True

    approved = run_check(changed, RunOptions(approve_policy=True), store=store, audit=audit)
    assert approved.config_change_pending is False


def test_changing_monitored_account_requires_approval(tmp_db):
    store = DedupeStore(tmp_db)
    evaluate_policy(_config(tmp_db), store)
    changed = _config(tmp_db, default_handle="someoneelse")
    assert evaluate_policy(changed, store).requires_approval is True


def test_disabling_dedupe_requires_approval(tmp_db):
    store = DedupeStore(tmp_db)
    evaluate_policy(_config(tmp_db), store)
    changed = _config(tmp_db, require_dedupe=False)
    decision = evaluate_policy(changed, store)
    assert decision.requires_approval is True
    assert any("dedupe" in c for c in decision.changes)


def test_enabling_replies_requires_approval(tmp_db):
    store = DedupeStore(tmp_db)
    evaluate_policy(_config(tmp_db), store)
    changed = _config(tmp_db, include_replies=True)
    assert evaluate_policy(changed, store).requires_approval is True


def test_changing_provider_requires_approval(tmp_db):
    store = DedupeStore(tmp_db)
    evaluate_policy(_config(tmp_db), store)
    changed = _config(tmp_db, source="approved_provider")
    decision = evaluate_policy(changed, store)
    assert decision.requires_approval is True
    assert any("provider" in c for c in decision.changes)


def test_fingerprint_is_stable_and_sensitive():
    a = sensitive_policy(_config(":memory:"))
    b = sensitive_policy(_config(":memory:"))
    assert policy_fingerprint(a) == policy_fingerprint(b)
    c = sensitive_policy(_config(":memory:", max_emails_per_hour=999))
    assert policy_fingerprint(a) != policy_fingerprint(c)


# --- guardrails / anomalies --------------------------------------------------


def test_guardrail_run_cap_suppresses_extra_emails(tmp_db):
    config = _config(tmp_db, dry_run=False, max_emails_per_run=2)
    report = run_check(config, RunOptions(), store=DedupeStore(tmp_db), audit=AuditLog(tmp_db))
    assert report.run.emails_sent == 2  # 3 candidates, 1 suppressed
    assert report.guardrail_triggered is True
    assert "too_many_emails_in_run" in report.run.anomaly_flags


def test_guardrail_hourly_cap_suppresses_extra_emails(tmp_db):
    # Single run, 3 fresh candidates, but the hourly budget is only 2 (and the
    # per-run cap is higher, so the HOUR cap is the binding constraint). This
    # genuinely suppresses a would-be send within one run.
    config = _config(tmp_db, dry_run=False, max_emails_per_run=5, max_emails_per_hour=2)
    report = run_check(config, RunOptions(), store=DedupeStore(tmp_db), audit=AuditLog(tmp_db))
    assert report.run.emails_sent == 2  # 3 candidates, 1 suppressed by the hourly cap
    assert report.guardrail_triggered is True
    assert "too_many_emails_in_hour" in report.run.anomaly_flags


def test_hourly_cap_accounts_across_runs(tmp_db):
    # Budget of 2; first run sends 2, leaving 0 for an immediate second run.
    config = _config(tmp_db, dry_run=False, max_emails_per_run=2, max_emails_per_hour=2)
    store, audit = DedupeStore(tmp_db), AuditLog(tmp_db)
    first = run_check(config, RunOptions(), store=store, audit=audit)
    assert first.run.emails_sent == 2
    assert audit.emails_in_last_hour() == 2  # carried forward into the next run


def test_repeated_api_failures_flagged():
    now = datetime(2026, 6, 23, 12, 0, tzinfo=UTC)
    from deedy_monitor.models import AuditRun

    def _run(errors):
        return AuditRun(
            run_id="x", started_at=now, source="x_api", account_handle="deedydas",
            errors=errors,
        )

    failing = _run(["X API error 500 while fetching posts"])
    recent = [_run(["source fetch failed"]), _run(["X API request timed out"])]
    flags = detect_history_anomalies(failing, recent)
    assert "repeated_api_failures" in flags


def test_disable_auto_send_is_detection_only(tmp_db):
    config = _config(tmp_db, dry_run=False, auto_send_email=False)
    store = DedupeStore(tmp_db)
    report = run_check(config, RunOptions(), store=store, audit=AuditLog(tmp_db))
    # Posts are detected but nothing is sent and state is untouched.
    assert report.run.new_posts == 3
    assert report.run.emails_sent == 0
    assert report.notified_posts == []
    assert store.count_seen() == 0
    assert "auto-send disabled" in (report.run.notes or "")


def test_review_before_send_disables_auto_send(tmp_db):
    config = _config(tmp_db, dry_run=False, review_before_send=True)
    report = run_check(config, RunOptions(), store=DedupeStore(tmp_db), audit=AuditLog(tmp_db))
    assert report.run.emails_sent == 0
    assert report.run.new_posts == 3


def test_dry_run_still_previews_even_if_auto_send_off(tmp_db):
    # An explicit --dry-run is an operator preview request and still shows posts.
    config = _config(tmp_db, dry_run=False, auto_send_email=False)
    report = run_check(config, RunOptions(dry_run=True), store=DedupeStore(tmp_db))
    assert len(report.notified_posts) == 3  # console preview


def test_unexpected_account_flagged(tmp_db):
    config = _config(tmp_db, dry_run=True)
    report = run_check(config, RunOptions(handle="elonmusk"), store=DedupeStore(tmp_db))
    assert any(f.startswith("unexpected_monitored_account") for f in report.run.anomaly_flags)


# --- period summaries --------------------------------------------------------


def test_daily_and_weekly_summary(tmp_db):
    audit = AuditLog(tmp_db)
    now = datetime.now(tz=UTC)
    from deedy_monitor.models import AuditRun

    # One recent run, one 10 days old.
    audit.save(AuditRun(run_id="recent", started_at=now, source="fixture",
                        account_handle="deedydas", emails_sent=3, new_posts=3))
    audit.save(AuditRun(run_id="old", started_at=now - timedelta(days=10),
                        finished_at=now - timedelta(days=10), source="fixture",
                        account_handle="deedydas", emails_sent=5, new_posts=5))

    assert audit.daily_summary()["total_runs"] == 1
    assert audit.daily_summary()["emails_sent"] == 3
    assert audit.weekly_summary()["total_runs"] == 1
    assert audit.summary()["total_runs"] == 2  # all-time includes the old run
