"""Approved third-party provider source adapter (placeholder).

For users who configure an approved, official-terms-compliant data provider
instead of the direct X API. This is a placeholder for the MVP: it defines the
interface and fails gracefully when not configured.

Compliance: only user-configured, approved API providers are permitted. No
scraping libraries, no unofficial endpoints.
"""

from __future__ import annotations

from ..models import AccountConfig, AppConfig, SourceResult
from .base import SourceAdapter


class ApprovedProviderSource(SourceAdapter):
    """Fetches posts from a user-configured approved provider.

    Placeholder for the MVP. Switching to a third-party provider is a policy
    change that requires explicit human approval (see CONSTITUTION.md L4).
    """

    kind = "approved_provider"

    def __init__(self, config: AppConfig) -> None:
        super().__init__(config)

    def fetch_latest(
        self,
        account: AccountConfig,
        since_id: str | None = None,
        limit: int | None = None,
    ) -> SourceResult:
        return SourceResult.failure(
            "approved_provider",
            account.handle,
            "Approved-provider source is not configured. Switching the source "
            "provider is a policy change requiring human approval. Use the fixture "
            "or official X API source instead.",
        )
