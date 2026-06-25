"""SQLite dedupe / state store.

Tracks which posts have already been notified so we never alert twice for the
same post. The primary dedupe key is ``source + post_id`` (see
``DetectedPost.dedupe_key``).

Dedupe failure must block notification (per the constitution) to avoid spam, so
callers should treat exceptions from this module as fatal for a run.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .models import DetectedPost

SCHEMA = """
CREATE TABLE IF NOT EXISTS seen_posts (
    dedupe_key       TEXT PRIMARY KEY,
    source           TEXT NOT NULL,
    post_id          TEXT NOT NULL,
    account_handle   TEXT NOT NULL,
    text             TEXT,
    url              TEXT,
    created_at       TEXT,
    post_type        TEXT,
    tags             TEXT,
    signal           TEXT,
    raw_payload_hash TEXT,
    notified         INTEGER NOT NULL DEFAULT 0,
    first_seen_at    TEXT NOT NULL,
    notified_at      TEXT,
    UNIQUE(source, post_id)
);
CREATE INDEX IF NOT EXISTS idx_seen_account ON seen_posts(account_handle);
CREATE INDEX IF NOT EXISTS idx_seen_post_id ON seen_posts(post_id);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Columns added after the initial release, for migrating older databases in place.
_ADDED_COLUMNS = {
    "text": "TEXT",
    "post_type": "TEXT",
    "tags": "TEXT",
    "signal": "TEXT",
    "raw_payload_hash": "TEXT",
}


def _utcnow() -> str:
    return datetime.now(tz=UTC).isoformat()


class DedupeStore:
    """A small SQLite-backed store of seen/notified posts."""

    def __init__(self, db_path: str | Path = "deedy_monitor.sqlite3") -> None:
        self.db_path = str(db_path)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        # Ensure parent dir exists for non-":memory:" paths.
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)
            conn.commit()

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """Add columns missing from a pre-existing seen_posts table."""
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(seen_posts)")}
        for column, ddl in _ADDED_COLUMNS.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE seen_posts ADD COLUMN {column} {ddl}")

    def has_seen(self, post: DetectedPost) -> bool:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT 1 FROM seen_posts WHERE dedupe_key = ?", (post.dedupe_key,)
            ).fetchone()
            return row is not None

    def is_notified(self, post: DetectedPost) -> bool:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT notified FROM seen_posts WHERE dedupe_key = ?", (post.dedupe_key,)
            ).fetchone()
            return bool(row["notified"]) if row else False

    def filter_new(self, posts: list[DetectedPost]) -> list[DetectedPost]:
        """Return only posts not yet recorded as notified."""
        return [p for p in posts if not self.is_notified(p)]

    def record_seen(self, post: DetectedPost) -> None:
        """Insert a post as seen (not yet notified). Idempotent on source+post_id."""
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO seen_posts
                    (dedupe_key, source, post_id, account_handle, text, url,
                     created_at, post_type, tags, signal, raw_payload_hash,
                     notified, first_seen_at, notified_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, NULL)
                """,
                (
                    post.dedupe_key,
                    post.source,
                    post.post_id,
                    post.account_handle,
                    post.text,
                    post.url,
                    post.created_at.isoformat(),
                    post.post_type,
                    json.dumps(post.tags),
                    post.signal,
                    post.raw_payload_hash,
                    _utcnow(),
                ),
            )
            conn.commit()

    def mark_notified(self, post: DetectedPost) -> None:
        """Mark a post as notified, recording it first if unseen."""
        self.record_seen(post)
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE seen_posts SET notified = 1, notified_at = ? WHERE dedupe_key = ?",
                (_utcnow(), post.dedupe_key),
            )
            conn.commit()

    def latest_seen_post_id(self, account_handle: str) -> str | None:
        """Highest post_id seen for an account (for since_id tracking)."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT post_id FROM seen_posts WHERE account_handle = ? "
                "ORDER BY post_id DESC LIMIT 1",
                (account_handle,),
            ).fetchone()
            return row["post_id"] if row else None

    def count_seen(self) -> int:
        with closing(self._connect()) as conn:
            return conn.execute("SELECT COUNT(*) AS n FROM seen_posts").fetchone()["n"]

    def get_seen(self, post: DetectedPost) -> dict | None:
        """Return the stored row for a post (with tags decoded), or None."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM seen_posts WHERE dedupe_key = ?", (post.dedupe_key,)
            ).fetchone()
            if row is None:
                return None
            record = dict(row)
            record["tags"] = json.loads(record["tags"]) if record.get("tags") else []
            return record

    # -- meta key/value (used to cache resolved X user IDs across runs) --------

    def get_meta(self, key: str) -> str | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            conn.commit()

    def get_author_id(self, handle: str) -> str | None:
        """Return the cached X user ID for a handle, if resolved before."""
        return self.get_meta(f"author_id:{handle.lstrip('@').lower()}")

    def set_author_id(self, handle: str, author_id: str) -> None:
        """Persist a resolved X user ID so we can skip username lookups later."""
        self.set_meta(f"author_id:{handle.lstrip('@').lower()}", author_id)
