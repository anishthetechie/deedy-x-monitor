"""Shared pytest fixtures for Deedy Watcher tests."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from deedy_monitor.audit import AuditLog
from deedy_monitor.models import AccountConfig, AppConfig, DetectedPost
from deedy_monitor.state import DedupeStore


@pytest.fixture
def tmp_db(tmp_path):
    """Path to a temporary SQLite DB file."""
    return str(tmp_path / "test.sqlite3")


@pytest.fixture
def app_config(tmp_db) -> AppConfig:
    """A fixture-mode AppConfig pointed at a temp DB (console notifications)."""
    return AppConfig(
        source="fixture",
        default_handle="deedydas",
        accounts=[AccountConfig(handle="deedydas", display_name="Deedy Das")],
        notification_mode="console",
        dry_run=True,
        database_path=tmp_db,
    )


@pytest.fixture
def store(tmp_db) -> DedupeStore:
    return DedupeStore(tmp_db)


@pytest.fixture
def audit_log(tmp_db) -> AuditLog:
    return AuditLog(tmp_db)


@pytest.fixture
def sample_post() -> DetectedPost:
    return DetectedPost(
        source="fixture",
        account_handle="deedydas",
        author_id="1234567890",
        post_id="1850000000000000099",
        text="Announcing a new AI model that beats GPT-4. Huge for startups and VC.",
        url="https://x.com/deedydas/status/1850000000000000099",
        created_at=datetime(2026, 6, 23, 12, 0, tzinfo=UTC),
        post_type="original",
        public_metrics={"like_count": 5000},
        raw_payload_hash="abc123",
    )
