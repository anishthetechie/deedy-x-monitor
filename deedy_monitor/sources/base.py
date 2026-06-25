"""Source adapter interface.

Every source (fixture, official X API, approved provider) implements
``fetch_latest`` and returns a normalized :class:`SourceResult`. Sources never
notify, dedupe, or classify; they only fetch and normalize.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from typing import Any

from ..models import AccountConfig, AppConfig, SourceKind, SourceResult


class SourceAdapter(ABC):
    """Abstract base for all post sources."""

    #: Concrete subclasses set this to their source kind.
    kind: SourceKind = "fixture"

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    @abstractmethod
    def fetch_latest(
        self,
        account: AccountConfig,
        since_id: str | None = None,
        limit: int | None = None,
    ) -> SourceResult:
        """Fetch the latest posts for ``account``.

        Implementations should:
        - prefer ``account.author_id`` over the handle when resolved,
        - respect ``since_id`` to fetch only newer posts,
        - cap results at ``limit`` (or ``config.max_posts_fetched_per_run``),
        - return a SourceResult (never raise for expected API/network errors).
        """
        raise NotImplementedError

    @staticmethod
    def hash_payload(payload: dict[str, Any]) -> str:
        """Stable hash of a raw payload, used for ``raw_payload_hash``."""
        encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()
