"""Source adapters for fetching posts from X or approved providers."""

from __future__ import annotations

from ..models import AppConfig, SourceKind
from .approved_provider import ApprovedProviderSource
from .base import SourceAdapter
from .fixture import FixtureSource
from .x_api import XSource


def build_source(
    config: AppConfig,
    source: SourceKind | None = None,
    id_cache: object | None = None,
) -> SourceAdapter:
    """Factory: return the configured source adapter instance.

    ``id_cache`` (e.g. the DedupeStore) lets the X API source persist resolved
    user IDs across runs to avoid repeated username lookups. It is ignored by
    sources that do not need it.
    """
    kind = source or config.source
    if kind == "x_api":
        return XSource(config, id_cache=id_cache)  # type: ignore[arg-type]
    if kind == "approved_provider":
        return ApprovedProviderSource(config)
    return FixtureSource(config)


__all__ = [
    "SourceAdapter",
    "FixtureSource",
    "XSource",
    "ApprovedProviderSource",
    "build_source",
]
