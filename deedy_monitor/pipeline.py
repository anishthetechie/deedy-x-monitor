"""Head Agent orchestration (deedy-watch-lead).

Coordinates the operational agents into one run:

  1. X Monitoring Agent  -> fetch latest posts
  2. Dedupe/State Agent  -> drop already-notified posts
  3. Classification Agent -> tag + signal + why-it-matters
  4. Notification Agent  -> email immediately (console fallback in dry-run)
  5. State Agent         -> mark notified
  6. Oversight/Audit     -> record the run

Implements human-over-the-loop oversight: normal notifications are sent
immediately without per-notification approval, and every action is audited.
Spam guardrails cap emails per run.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .audit import AuditLog
from .classify import safe_classify
from .models import AccountConfig, AppConfig, AuditRun, DetectedPost, NotificationTarget
from .notifications import build_notifier
from .oversight import detect_history_anomalies, evaluate_policy
from .sources import build_source
from .state import DedupeStore


@dataclass
class RunOptions:
    """Per-invocation options layered on top of AppConfig."""

    dry_run: bool = False
    include_replies: bool = False
    include_reposts: bool = False
    once: bool = True
    handle: str | None = None
    approve_policy: bool = False


@dataclass
class RunReport:
    """Human-readable result of a pipeline run."""

    run: AuditRun
    notified_posts: list[DetectedPost] = field(default_factory=list)
    skipped_filtered: int = 0
    guardrail_triggered: bool = False
    state_failure: bool = False
    config_change_pending: bool = False


def _block_for_state_failure(
    run: AuditRun, audit: AuditLog, report: RunReport, reason: str
) -> RunReport:
    """Record a state/dedupe failure and block all sending for this run.

    Per the constitution, dedupe failure must block notification to avoid
    duplicate spam — so we send nothing, log the failure, and return.
    """
    run.errors.append(f"state/dedupe unavailable: {reason}")
    run.suspicious_events.append(
        "State layer unavailable; notifications blocked to prevent duplicate spam."
    )
    report.state_failure = True
    audit.save(run)
    return report


def _passes_type_filter(
    post: DetectedPost, account: AccountConfig, opts: RunOptions
) -> bool:
    """Apply reply/repost/quote inclusion policy."""
    if post.post_type == "reply":
        return account.include_replies or opts.include_replies
    if post.post_type == "repost":
        return account.include_reposts or opts.include_reposts
    if post.post_type == "quote":
        return account.include_quotes
    return True  # original / unknown always pass


def run_check(
    config: AppConfig,
    opts: RunOptions | None = None,
    *,
    store: DedupeStore | None = None,
    audit: AuditLog | None = None,
) -> RunReport:
    """Execute one monitoring run and return a report."""
    opts = opts or RunOptions()
    dry_run = opts.dry_run or config.dry_run

    store = store or DedupeStore(config.database_path)
    audit = audit or AuditLog(config.database_path)

    account = config.account_for(opts.handle)
    # Auto-send can be disabled (AUTO_SEND_EMAIL=false / REVIEW_BEFORE_SEND=true /
    # per-account auto_send_email=false). When disabled, a real run becomes
    # detection-only (it never sends); an explicit --dry-run still previews.
    auto_send = (
        config.auto_send_email
        and account.auto_send_email
        and not config.review_before_send
    )
    detection_only = not auto_send and not dry_run

    source = build_source(config, id_cache=store)
    notifier = build_notifier(config, force_console=dry_run)

    run = audit.start_run(source=source.kind, account_handle=account.handle, dry_run=dry_run)
    report = RunReport(run=run)

    # Policy-approval gate: sensitive config changes require human approval
    # before they govern a real run. (Read-only in dry-run.)
    try:
        decision = evaluate_policy(
            config, store, approve=opts.approve_policy, persist=not dry_run
        )
    except Exception as exc:  # noqa: BLE001 - policy read needs healthy state
        return _block_for_state_failure(run, audit, report, f"reading policy: {exc}")
    if decision.changes:
        run.config_changes = decision.changes
    if decision.requires_approval:
        run.anomaly_flags.append("config_change_requires_approval")
        run.suspicious_events.append(
            "Config change requires human approval: "
            + "; ".join(decision.changes)
            + ". Run `deedy_monitor approve-policy` to approve."
        )
        # Real runs are blocked until approved; dry-run still previews via console.
        if not dry_run:
            report.config_change_pending = True
            audit.save(run)
            return report

    # Unexpected monitored account (e.g. a --handle override away from default).
    if account.handle.lstrip("@").lower() != config.default_handle.lstrip("@").lower():
        run.anomaly_flags.append(
            f"unexpected_monitored_account: @{account.handle} (default @{config.default_handle})"
        )

    # State read for since_id tracking. If state is unavailable and dedupe is
    # required, block sending entirely to avoid duplicate spam.
    since_id: str | None = None
    if config.require_dedupe:
        try:
            since_id = store.latest_seen_post_id(account.handle)
        except Exception as exc:  # noqa: BLE001 - any state failure must block sending
            return _block_for_state_failure(run, audit, report, f"reading state: {exc}")

    # 1. Fetch
    result = source.fetch_latest(account, since_id=since_id)
    run.posts_fetched = result.fetched_count
    if not result.ok:
        run.errors.append(result.error or "source fetch failed")
    if result.rate_limited:
        run.rate_limit_warnings.append("source reported rate limiting")

    # 2. Type filter (replies/reposts/quotes policy)
    candidates = [p for p in result.posts if _passes_type_filter(p, account, opts)]
    report.skipped_filtered = len(result.posts) - len(candidates)

    # 3. Dedupe (block sending on failure)
    if config.require_dedupe:
        try:
            new_posts = store.filter_new(candidates)
        except Exception as exc:  # noqa: BLE001 - dedupe failure must block sending
            return _block_for_state_failure(run, audit, report, f"dedupe check: {exc}")
    else:
        run.suspicious_events.append("dedupe disabled for this run")
        new_posts = candidates
    run.duplicates_skipped = len(candidates) - len(new_posts)
    run.new_posts = len(new_posts)

    # Auto-send disabled: detect and audit only, never send. State is left
    # untouched so the posts are delivered once auto-send is re-enabled.
    if detection_only:
        run.notes = (
            "auto-send disabled (AUTO_SEND_EMAIL=false / REVIEW_BEFORE_SEND=true); "
            "detection only, 0 emails sent"
        )
        run.anomaly_flags.extend(detect_history_anomalies(run, audit.recent(limit=5)))
        run.anomaly_flags = list(dict.fromkeys(run.anomaly_flags))
        audit.save(run)
        return report

    # Spam guardrails: cap per run AND per trailing hour (hourly applies to real
    # runs; dry-run previews up to the per-run cap).
    prior_hour_emails = 0 if dry_run else audit.emails_in_last_hour()
    hour_remaining = max(0, config.max_emails_per_hour - prior_hour_emails)
    if dry_run or hour_remaining > config.max_emails_per_run:
        effective_cap, binding = config.max_emails_per_run, "run"
    else:
        effective_cap, binding = hour_remaining, "hour"

    # 4. Classify + 5. Notify + 6. Mark notified
    emails_this_run = 0
    for post in new_posts:
        # Classification must never block notification; safe_classify degrades to
        # signal='unclassified' on failure instead of raising.
        enriched = safe_classify(post) if account.classify else post

        if emails_this_run >= effective_cap:
            report.guardrail_triggered = True
            if binding == "hour":
                run.anomaly_flags.append("too_many_emails_in_hour")
                run.suspicious_events.append(
                    f"MAX_EMAILS_PER_HOUR={config.max_emails_per_hour} would be "
                    "exceeded; remaining posts deferred"
                )
            else:
                run.anomaly_flags.append("too_many_emails_in_run")
                run.suspicious_events.append(
                    f"MAX_EMAILS_PER_RUN={config.max_emails_per_run} reached; "
                    "remaining posts deferred"
                )
            break

        target = NotificationTarget(
            mode=config.notification_mode,
            email_to=account.email_to or config.email_to,
            email_from=config.email_from,
        )
        outcome = notifier.send(enriched, target)
        if outcome.sent:
            emails_this_run += 1
            report.notified_posts.append(enriched)
            # Dry-run is side-effect-free on dedupe state: it never advances the
            # seen/notified records, so it stays repeatable and never suppresses a
            # future real notification.
            if not dry_run:
                try:
                    store.mark_notified(enriched)
                except Exception as exc:  # noqa: BLE001 - email already sent; surface it
                    run.anomaly_flags.append("state_write_failure")
                    run.suspicious_events.append(
                        f"sent but failed to persist notified state ({post.post_id}): "
                        f"{exc}; post may re-notify on a future run"
                    )
        elif not dry_run:
            run.errors.append(f"notify failed ({post.post_id}): {outcome.detail}")
            # Record as seen so a broken channel doesn't cause re-fetch spam, but
            # do NOT mark notified, so it retries once the channel works.
            store.record_seen(enriched)

    run.emails_sent = emails_this_run

    # 7. Anomaly screen across recent history (repeated API/SMTP failures).
    run.anomaly_flags.extend(detect_history_anomalies(run, audit.recent(limit=5)))
    run.anomaly_flags = list(dict.fromkeys(run.anomaly_flags))  # de-dupe, keep order

    audit.save(run)
    return report
