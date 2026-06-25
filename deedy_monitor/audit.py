"""Oversight / audit logging layer.

Persists one :class:`AuditRun` record per run to SQLite so a human can review
what the agent did after the fact (human-over-the-loop oversight). Tracks posts
fetched, new posts, emails sent, duplicates skipped, errors, rate-limit
warnings, config changes, and suspicious events.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .models import AuditRun, SourceKind

AUDIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_runs (
    run_id              TEXT PRIMARY KEY,
    started_at          TEXT NOT NULL,
    finished_at         TEXT,
    source              TEXT NOT NULL,
    account_handle      TEXT NOT NULL,
    dry_run             INTEGER NOT NULL DEFAULT 0,
    posts_fetched       INTEGER NOT NULL DEFAULT 0,
    new_posts           INTEGER NOT NULL DEFAULT 0,
    duplicates_skipped  INTEGER NOT NULL DEFAULT 0,
    emails_sent         INTEGER NOT NULL DEFAULT 0,
    errors              TEXT,
    rate_limit_warnings TEXT,
    config_changes      TEXT,
    suspicious_events   TEXT,
    anomaly_flags       TEXT,
    notes               TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_started ON audit_runs(started_at);
"""

# Columns added after the initial release, for migrating older databases in place.
_ADDED_COLUMNS = {"anomaly_flags": "TEXT"}


def _utcnow() -> datetime:
    return datetime.now(tz=UTC)


class AuditLog:
    """SQLite-backed audit log."""

    def __init__(self, db_path: str | Path = "deedy_monitor.sqlite3") -> None:
        self.db_path = str(db_path)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            conn.executescript(AUDIT_SCHEMA)
            self._migrate(conn)
            conn.commit()

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """Add columns missing from a pre-existing audit_runs table."""
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(audit_runs)")}
        for column, ddl in _ADDED_COLUMNS.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE audit_runs ADD COLUMN {column} {ddl}")

    def start_run(
        self, source: SourceKind, account_handle: str, dry_run: bool = False
    ) -> AuditRun:
        """Create and return a new in-progress AuditRun."""
        return AuditRun(
            run_id=uuid.uuid4().hex,
            started_at=_utcnow(),
            source=source,
            account_handle=account_handle,
            dry_run=dry_run,
        )

    def save(self, run: AuditRun) -> None:
        """Persist (insert or update) an audit run."""
        if run.finished_at is None:
            run.finished_at = _utcnow()
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO audit_runs (
                    run_id, started_at, finished_at, source, account_handle, dry_run,
                    posts_fetched, new_posts, duplicates_skipped, emails_sent,
                    errors, rate_limit_warnings, config_changes, suspicious_events,
                    anomaly_flags, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    finished_at=excluded.finished_at,
                    posts_fetched=excluded.posts_fetched,
                    new_posts=excluded.new_posts,
                    duplicates_skipped=excluded.duplicates_skipped,
                    emails_sent=excluded.emails_sent,
                    errors=excluded.errors,
                    rate_limit_warnings=excluded.rate_limit_warnings,
                    config_changes=excluded.config_changes,
                    suspicious_events=excluded.suspicious_events,
                    anomaly_flags=excluded.anomaly_flags,
                    notes=excluded.notes
                """,
                (
                    run.run_id,
                    run.started_at.isoformat(),
                    run.finished_at.isoformat(),
                    run.source,
                    run.account_handle,
                    int(run.dry_run),
                    run.posts_fetched,
                    run.new_posts,
                    run.duplicates_skipped,
                    run.emails_sent,
                    json.dumps(run.errors),
                    json.dumps(run.rate_limit_warnings),
                    json.dumps(run.config_changes),
                    json.dumps(run.suspicious_events),
                    json.dumps(run.anomaly_flags),
                    run.notes,
                ),
            )
            conn.commit()

    def latest(self) -> AuditRun | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM audit_runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            return _row_to_run(row) if row else None

    def recent(self, limit: int = 10) -> list[AuditRun]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM audit_runs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [_row_to_run(r) for r in rows]

    def summary(self, since: datetime | None = None) -> dict[str, int]:
        """Aggregate totals across runs, optionally only those at/after ``since``."""
        where = ""
        params: tuple = ()
        if since is not None:
            where = "WHERE started_at >= ?"
            params = (since.isoformat(),)
        with closing(self._connect()) as conn:
            row = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_runs,
                    COALESCE(SUM(posts_fetched), 0) AS posts_fetched,
                    COALESCE(SUM(new_posts), 0) AS new_posts,
                    COALESCE(SUM(duplicates_skipped), 0) AS duplicates_skipped,
                    COALESCE(SUM(emails_sent), 0) AS emails_sent
                FROM audit_runs {where}
                """,
                params,
            ).fetchone()
            return dict(row) if row else {}

    def daily_summary(self, now: datetime | None = None) -> dict[str, int]:
        """Totals over the last 24 hours."""
        now = now or _utcnow()
        return self.summary(since=now - timedelta(days=1))

    def weekly_summary(self, now: datetime | None = None) -> dict[str, int]:
        """Totals over the last 7 days."""
        now = now or _utcnow()
        return self.summary(since=now - timedelta(days=7))

    def emails_in_last_hour(self, now: datetime | None = None) -> int:
        """Emails sent across all runs in the trailing hour (for hourly guardrail)."""
        now = now or _utcnow()
        cutoff = (now - timedelta(hours=1)).isoformat()
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(emails_sent), 0) AS n FROM audit_runs "
                "WHERE finished_at >= ?",
                (cutoff,),
            ).fetchone()
            return int(row["n"]) if row else 0

    def anomaly_flags_summary(self, since: datetime | None = None) -> dict[str, int]:
        """Count occurrences of each anomaly flag across recent runs."""
        counts: dict[str, int] = {}
        for run in self.recent(limit=500):
            if since is not None and run.started_at < since:
                continue
            for flag in run.anomaly_flags:
                counts[flag] = counts.get(flag, 0) + 1
        return counts


def _row_to_run(row: sqlite3.Row) -> AuditRun:
    return AuditRun(
        run_id=row["run_id"],
        started_at=datetime.fromisoformat(row["started_at"]),
        finished_at=datetime.fromisoformat(row["finished_at"]) if row["finished_at"] else None,
        source=row["source"],
        account_handle=row["account_handle"],
        dry_run=bool(row["dry_run"]),
        posts_fetched=row["posts_fetched"],
        new_posts=row["new_posts"],
        duplicates_skipped=row["duplicates_skipped"],
        emails_sent=row["emails_sent"],
        errors=json.loads(row["errors"] or "[]"),
        rate_limit_warnings=json.loads(row["rate_limit_warnings"] or "[]"),
        config_changes=json.loads(row["config_changes"] or "[]"),
        suspicious_events=json.loads(row["suspicious_events"] or "[]"),
        anomaly_flags=json.loads(_col(row, "anomaly_flags") or "[]"),
        notes=row["notes"],
    )


def _col(row: sqlite3.Row, name: str) -> str | None:
    """Read a column that may be absent on freshly-migrated rows."""
    try:
        return row[name]
    except (IndexError, KeyError):
        return None
