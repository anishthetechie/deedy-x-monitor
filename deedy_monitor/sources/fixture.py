"""Fixture/sample source.

Reads posts from a bundled JSON file so the full pipeline can run with fake
data (dry-run, tests, demos) without any X API credentials. This is the
default source when no bearer token is configured.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..models import AccountConfig, DetectedPost, SourceResult
from .base import SourceAdapter

DEFAULT_FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "sample_posts.json"


class FixtureSource(SourceAdapter):
    """Loads normalized posts from a local JSON fixture."""

    kind = "fixture"

    def __init__(self, config, fixture_path: Path | None = None) -> None:  # noqa: ANN001
        super().__init__(config)
        self.fixture_path = fixture_path or DEFAULT_FIXTURE

    def fetch_latest(
        self,
        account: AccountConfig,
        since_id: str | None = None,
        limit: int | None = None,
    ) -> SourceResult:
        if not self.fixture_path.exists():
            return SourceResult.failure(
                "fixture", account.handle, f"fixture not found: {self.fixture_path}"
            )
        try:
            data = json.loads(self.fixture_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return SourceResult.failure("fixture", account.handle, f"bad fixture JSON: {exc}")

        author_id = data.get("author_id")
        handle = data.get("account_handle", account.handle)
        cap = limit or self.config.max_posts_fetched_per_run

        posts: list[DetectedPost] = []
        for raw in data.get("posts", []):
            post = self._normalize(raw, handle, author_id)
            if since_id is not None and post.post_id <= since_id:
                continue
            posts.append(post)

        posts.sort(key=lambda p: p.created_at)
        posts = posts[-cap:] if cap else posts

        return SourceResult(
            source="fixture",
            account_handle=handle,
            posts=posts,
            ok=True,
            fetched_count=len(posts),
        )

    def _normalize(
        self, raw: dict[str, Any], handle: str, author_id: str | None
    ) -> DetectedPost:
        post_id = str(raw["post_id"])
        return DetectedPost(
            source="fixture",
            account_handle=handle,
            author_id=author_id,
            post_id=post_id,
            text=raw.get("text", ""),
            url=f"https://x.com/{handle}/status/{post_id}",
            created_at=self._parse_dt(raw.get("created_at")),
            post_type=raw.get("post_type", "original"),
            public_metrics=raw.get("public_metrics", {}),
            entities=raw.get("entities", {}),
            raw_payload_hash=self.hash_payload(raw),
            raw_payload_json=raw,
        )

    @staticmethod
    def _parse_dt(value: str | None) -> datetime:
        if not value:
            return datetime.now(tz=UTC)
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
