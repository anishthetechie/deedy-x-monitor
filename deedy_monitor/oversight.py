"""Oversight: policy-change approval gate and anomaly detection.

Human-over-the-loop model:
- Normal notifications send immediately, with no per-email review.
- Sensitive *configuration/policy* changes require explicit human approval
  before they govern a real run. We detect changes by fingerprinting the
  approval-gated fields and comparing against the last approved baseline
  (stored in the dedupe store's ``meta`` table).
- Every run is screened for anomalies, which are recorded on the AuditRun.

Approval-gated fields (per the constitution): EMAIL_TO, monitored account(s),
source provider, dedupe enablement, rate limits, and replies/reposts inclusion.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Protocol

from .models import AppConfig, AuditRun

APPROVED_FP_KEY = "approved_policy_fp"
APPROVED_POLICY_KEY = "approved_policy_json"

# A run is flagged if this many of the last few runs (incl. the current one)
# show the same failure class.
REPEATED_FAILURE_THRESHOLD = 3
RECENT_WINDOW = 5

# Human-readable labels for changed policy keys.
_POLICY_LABELS = {
    "email_to": "EMAIL_TO",
    "default_handle": "monitored account",
    "accounts": "monitored accounts",
    "source": "source provider",
    "require_dedupe": "dedupe enabled",
    "max_emails_per_run": "MAX_EMAILS_PER_RUN",
    "max_emails_per_hour": "MAX_EMAILS_PER_HOUR",
    "max_posts_fetched_per_run": "MAX_POSTS_FETCHED_PER_RUN",
    "include_replies": "include_replies",
    "include_reposts": "include_reposts",
}


class MetaStore(Protocol):
    """Minimal interface needed to persist the approved policy baseline."""

    def get_meta(self, key: str) -> str | None: ...
    def set_meta(self, key: str, value: str) -> None: ...


# ---------------------------------------------------------------------------
# Policy fingerprinting & approval
# ---------------------------------------------------------------------------


def sensitive_policy(config: AppConfig) -> dict:
    """Extract only the approval-gated fields, normalized for stable comparison."""
    accounts = sorted(
        (
            {
                "handle": a.handle.lstrip("@").lower(),
                "email_to": a.email_to,
                "include_replies": a.include_replies,
                "include_reposts": a.include_reposts,
            }
            for a in config.accounts
        ),
        key=lambda d: d["handle"],
    )
    return {
        "email_to": config.email_to,
        "default_handle": config.default_handle.lstrip("@").lower(),
        "accounts": accounts,
        "source": config.source,
        "require_dedupe": config.require_dedupe,
        "max_emails_per_run": config.max_emails_per_run,
        "max_emails_per_hour": config.max_emails_per_hour,
        "max_posts_fetched_per_run": config.max_posts_fetched_per_run,
        "include_replies": config.include_replies,
        "include_reposts": config.include_reposts,
    }


def policy_fingerprint(policy: dict) -> str:
    encoded = json.dumps(policy, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def diff_policy(old: dict | None, new: dict) -> list[str]:
    """Human-readable list of changed policy fields."""
    old = old or {}
    changes: list[str] = []
    for key in sorted(set(old) | set(new)):
        if old.get(key) != new.get(key):
            label = _POLICY_LABELS.get(key, key)
            changes.append(f"{label}: {old.get(key)!r} -> {new.get(key)!r}")
    return changes


@dataclass
class PolicyDecision:
    """Outcome of a policy-approval check."""

    approved: bool
    requires_approval: bool
    changes: list[str] = field(default_factory=list)
    bootstrap: bool = False


def evaluate_policy(
    config: AppConfig,
    store: MetaStore,
    *,
    approve: bool = False,
    persist: bool = True,
) -> PolicyDecision:
    """Compare the current config against the approved baseline.

    - ``approve=True`` records the current config as the new approved baseline.
    - The first ever check (no baseline) bootstraps the baseline (deployment is
      treated as the initial approval) and is persisted only when ``persist``.
    - A changed config without approval returns ``requires_approval=True``.
    """
    current = sensitive_policy(config)
    current_fp = policy_fingerprint(current)
    stored_fp = store.get_meta(APPROVED_FP_KEY)
    stored_json = store.get_meta(APPROVED_POLICY_KEY)
    stored_policy = json.loads(stored_json) if stored_json else None

    def _store_baseline() -> None:
        store.set_meta(APPROVED_FP_KEY, current_fp)
        store.set_meta(APPROVED_POLICY_KEY, json.dumps(current, sort_keys=True))

    if approve:
        changes = diff_policy(stored_policy, current)
        _store_baseline()
        return PolicyDecision(
            approved=True, requires_approval=False, changes=changes,
            bootstrap=stored_policy is None,
        )

    if stored_fp is None:
        if persist:
            _store_baseline()
        return PolicyDecision(approved=True, requires_approval=False, bootstrap=True)

    if stored_fp == current_fp:
        return PolicyDecision(approved=True, requires_approval=False)

    return PolicyDecision(
        approved=False,
        requires_approval=True,
        changes=diff_policy(stored_policy, current),
    )


# ---------------------------------------------------------------------------
# Anomaly detection
# ---------------------------------------------------------------------------


def categorize_failures(run: AuditRun) -> dict[str, bool]:
    """Classify a run's errors/events into failure kinds."""
    blob = " ".join(run.errors + run.suspicious_events).lower()
    return {
        "api": any(k in blob for k in ("fetch", "x api", "source")),
        "smtp": any(k in blob for k in ("smtp", "notify", "email")),
        "state": "state" in blob or "persist notified" in blob,
    }


def detect_history_anomalies(run: AuditRun, recent_runs: list[AuditRun]) -> list[str]:
    """Flag repeated API/SMTP failures across the recent window (incl. ``run``)."""
    window = ([run] + list(recent_runs))[:RECENT_WINDOW]
    api = sum(1 for r in window if categorize_failures(r)["api"])
    smtp = sum(1 for r in window if categorize_failures(r)["smtp"])
    flags: list[str] = []
    if api >= REPEATED_FAILURE_THRESHOLD:
        flags.append("repeated_api_failures")
    if smtp >= REPEATED_FAILURE_THRESHOLD:
        flags.append("repeated_smtp_failures")
    return flags
