"""End-to-end pipeline tests using the fixture source and a temp DB."""

from __future__ import annotations

from deedy_monitor.audit import AuditLog
from deedy_monitor.models import AppConfig
from deedy_monitor.pipeline import RunOptions, run_check
from deedy_monitor.state import DedupeStore


def test_dry_run_notifies_new_posts(app_config: AppConfig):
    report = run_check(app_config, RunOptions(dry_run=True, once=True))
    # Fixture has 3 original posts (replies/reposts excluded by default).
    assert report.run.new_posts == 3
    assert len(report.notified_posts) == 3
    assert report.run.dry_run is True


def test_replies_and_reposts_excluded_by_default(app_config: AppConfig):
    report = run_check(app_config, RunOptions(dry_run=True))
    types = {p.post_type for p in report.notified_posts}
    assert "reply" not in types
    assert "repost" not in types


def test_include_replies_flag(app_config: AppConfig):
    report = run_check(app_config, RunOptions(dry_run=True, include_replies=True))
    types = {p.post_type for p in report.notified_posts}
    assert "reply" in types


def test_no_double_notify_across_runs(app_config: AppConfig, tmp_db):
    store = DedupeStore(tmp_db)
    audit = AuditLog(tmp_db)
    # First run notifies in non-dry mode so posts get marked notified.
    live_config = app_config.model_copy(update={"dry_run": False})
    first = run_check(live_config, RunOptions(once=True), store=store, audit=audit)
    assert first.run.new_posts == 3
    # Second run should find nothing new.
    second = run_check(live_config, RunOptions(once=True), store=store, audit=audit)
    assert second.run.new_posts == 0
    assert second.run.duplicates_skipped == 0  # filtered by since_id before dedupe


def test_audit_run_is_recorded(app_config: AppConfig, tmp_db):
    run_check(app_config, RunOptions(dry_run=True), audit=AuditLog(tmp_db))
    latest = AuditLog(tmp_db).latest()
    assert latest is not None
    assert latest.source == "fixture"
    assert latest.account_handle == "deedydas"


def test_classification_applied_to_notified_posts(app_config: AppConfig):
    report = run_check(app_config, RunOptions(dry_run=True))
    for post in report.notified_posts:
        assert post.tags  # every notified post is tagged
        assert post.why_it_matters


def test_dry_run_does_not_mark_notified(app_config: AppConfig, tmp_db):
    store = DedupeStore(tmp_db)
    report = run_check(app_config, RunOptions(dry_run=True), store=store, audit=AuditLog(tmp_db))
    assert len(report.notified_posts) == 3
    # Dry-run is side-effect-free: nothing is recorded or marked notified.
    assert store.count_seen() == 0
    for post in report.notified_posts:
        assert store.is_notified(post) is False


def test_notification_success_marks_notified(app_config: AppConfig, tmp_db):
    store = DedupeStore(tmp_db)
    live_config = app_config.model_copy(update={"dry_run": False})
    report = run_check(live_config, RunOptions(once=True), store=store, audit=AuditLog(tmp_db))
    assert report.run.emails_sent == 3
    for post in report.notified_posts:
        row = store.get_seen(post)
        assert row is not None
        assert row["notified"] == 1
        assert row["notified_at"] is not None


def test_classification_failure_still_sends(app_config: AppConfig, tmp_db, monkeypatch):
    # Force the classifier to blow up; notifications must still go out.
    def boom(_post):
        raise RuntimeError("classifier exploded")

    monkeypatch.setattr("deedy_monitor.classify.classify_post", boom)
    report = run_check(app_config, RunOptions(dry_run=True), store=DedupeStore(tmp_db))
    assert len(report.notified_posts) == 3
    for post in report.notified_posts:
        assert post.signal == "unclassified"


class _BrokenStore(DedupeStore):
    """A store whose dedupe check fails, to simulate state unavailability."""

    def filter_new(self, posts):  # type: ignore[override]
        raise RuntimeError("database is locked")


def test_state_failure_blocks_sending(app_config: AppConfig, tmp_db):
    broken = _BrokenStore(tmp_db)
    live_config = app_config.model_copy(update={"dry_run": False})
    report = run_check(live_config, RunOptions(once=True), store=broken, audit=AuditLog(tmp_db))

    # Sending is blocked entirely; no posts notified, none marked.
    assert report.state_failure is True
    assert report.notified_posts == []
    assert report.run.emails_sent == 0
    assert any("state/dedupe unavailable" in e for e in report.run.errors)
    assert broken.count_seen() == 0
