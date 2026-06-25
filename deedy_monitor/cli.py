"""Typer CLI for Deedy Watcher.

Commands:
    check            Run one monitoring cycle (supports --once/--dry-run/...).
    latest           Show the latest posts the source would return.
    test-notification  Send a sample notification through the active channel.
    audit latest     Show the most recent audit run.
    audit summary    Show aggregate audit totals.
"""

from __future__ import annotations

from datetime import UTC, datetime

import typer
from rich.console import Console
from rich.table import Table

from .audit import AuditLog
from .config import PROJECT_ROOT, load_config
from .models import DetectedPost, NotificationTarget
from .notifications import EmailNotifier, build_notifier
from .notifications.email_smtp import email_activated
from .pipeline import RunOptions, run_check
from .sources import build_source
from .state import DedupeStore

app = typer.Typer(
    add_completion=False,
    help="Deedy Watcher: notify Anish when @deedydas posts on X.",
    no_args_is_help=True,
)
audit_app = typer.Typer(help="Inspect audit logs.", no_args_is_help=True)
app.add_typer(audit_app, name="audit")
config_app = typer.Typer(help="Configuration diagnostics.", no_args_is_help=True)
app.add_typer(config_app, name="config")

console = Console()


@app.command()
def check(
    once: bool = typer.Option(False, "--once", help="Run a single cycle and exit."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Use console notifications; never send real email."
    ),
    include_replies: bool = typer.Option(
        False, "--include-replies", help="Include reply posts this run."
    ),
    include_reposts: bool = typer.Option(
        False, "--include-reposts", help="Include repost posts this run."
    ),
    handle: str | None = typer.Option(None, "--handle", help="Override monitored handle."),
    approve_policy: bool = typer.Option(
        False, "--approve-policy", help="Approve a pending config change for this run."
    ),
) -> None:
    """Run one monitoring cycle: fetch, dedupe, classify, notify, audit."""
    config = load_config()
    opts = RunOptions(
        dry_run=dry_run,
        include_replies=include_replies,
        include_reposts=include_reposts,
        once=once,
        handle=handle,
        approve_policy=approve_policy,
    )
    report = run_check(config, opts)
    run = report.run

    if report.config_change_pending:
        console.print("[red]BLOCKED:[/red] config change requires human approval.")
        for change in run.config_changes:
            console.print(f"  - {change}")
        console.print(
            "  Review, then run [bold]deedy_monitor approve-policy[/bold] "
            "(or re-run with --approve-policy)."
        )
        return

    mode = "DRY-RUN" if (dry_run or config.dry_run) else "LIVE"
    console.print(
        f"[bold]Run complete[/bold] ({mode}) — source={run.source} "
        f"account=@{run.account_handle}"
    )
    console.print(
        f"  fetched={run.posts_fetched}  new={run.new_posts}  "
        f"notified={run.emails_sent}  duplicates={run.duplicates_skipped}  "
        f"filtered={report.skipped_filtered}"
    )
    if run.errors:
        for err in run.errors:
            console.print(f"  [yellow]warning:[/yellow] {err}")
    for flag in run.anomaly_flags:
        console.print(f"  [red]anomaly:[/red] {flag}")
    if run.new_posts == 0 and not run.errors:
        console.print("  No new qualifying posts.")


@app.command()
def latest(
    handle: str | None = typer.Option(None, "--handle", help="Override monitored handle."),
    limit: int = typer.Option(10, "--limit", help="Max posts to show."),
) -> None:
    """Show the latest posts the configured source returns (no notify, no dedupe)."""
    config = load_config()
    account = config.account_for(handle)
    source = build_source(config)
    result = source.fetch_latest(account, limit=limit)

    if not result.ok:
        console.print(f"[red]Source error:[/red] {result.error}")
        raise typer.Exit(code=0)

    if not result.posts:
        console.print(f"No posts returned for @{account.handle} from {result.source}.")
        return

    table = Table(title=f"Latest @{account.handle} posts ({result.source})")
    table.add_column("post_id", style="cyan", no_wrap=True)
    table.add_column("type")
    table.add_column("created_at")
    table.add_column("text")
    for post in result.posts[-limit:]:
        text = post.text if len(post.text) <= 70 else post.text[:67] + "..."
        table.add_row(post.post_id, post.post_type, post.created_at.isoformat(), text)
    console.print(table)


@app.command(name="test-notification")
def test_notification(
    dry_run: bool = typer.Option(
        False,
        "--dry-run/--no-dry-run",
        help="Force a console preview instead of the configured (e.g. SMTP) channel.",
    ),
) -> None:
    """Send a sample notification through the active channel to verify wiring.

    By default this uses the real configured channel — so with valid SMTP +
    DEEDY_EMAIL_ACTIVATED=true it sends an actual email. Pass --dry-run to force
    a console preview instead.
    """
    config = load_config()
    notifier = build_notifier(config, force_console=dry_run)
    sample = DetectedPost(
        source="fixture",
        account_handle=config.default_handle,
        post_id="0",
        text="This is a TEST notification from Deedy Watcher. If you can read this, the "
        "notification channel is wired correctly.",
        url=f"https://x.com/{config.default_handle}",
        created_at=datetime.now(tz=UTC),
        post_type="original",
        tags=["other"],
        signal="normal",
        why_it_matters="Verifying the notification channel.",
        raw_payload_hash="test",
    )
    target = NotificationTarget(
        mode=config.notification_mode, email_to=config.email_to, email_from=config.email_from
    )
    outcome = notifier.send(sample, target)
    status = "[green]sent[/green]" if outcome.sent else "[yellow]not sent[/yellow]"
    console.print(f"Channel: {outcome.channel} — {status}")
    if outcome.detail:
        console.print(f"  {outcome.detail}")


@audit_app.command("latest")
def audit_latest() -> None:
    """Show the most recent audit run."""
    config = load_config()
    run = AuditLog(config.database_path).latest()
    if run is None:
        console.print("No audit runs recorded yet.")
        return
    console.print(f"[bold]Latest run[/bold] {run.run_id}")
    console.print(f"  started:   {run.started_at.isoformat()}")
    console.print(f"  finished:  {run.finished_at.isoformat() if run.finished_at else '-'}")
    console.print(f"  source:    {run.source}  account=@{run.account_handle}")
    console.print(f"  dry_run:   {run.dry_run}")
    console.print(
        f"  fetched={run.posts_fetched}  new={run.new_posts}  "
        f"notified={run.emails_sent}  duplicates={run.duplicates_skipped}"
    )
    for err in run.errors:
        console.print(f"  [yellow]error:[/yellow] {err}")
    for change in run.config_changes:
        console.print(f"  [magenta]config change:[/magenta] {change}")
    for flag in run.anomaly_flags:
        console.print(f"  [red]anomaly:[/red] {flag}")
    for evt in run.suspicious_events:
        console.print(f"  [red]suspicious:[/red] {evt}")


@audit_app.command("summary")
def audit_summary(
    period: str = typer.Option(
        "all", "--period", help="Summary window: all | day | week."
    ),
) -> None:
    """Show aggregate totals across audit runs (all-time, daily, or weekly)."""
    log = AuditLog(load_config().database_path)
    if period == "day":
        totals, title = log.daily_summary(), "Audit summary (last 24h)"
    elif period == "week":
        totals, title = log.weekly_summary(), "Audit summary (last 7d)"
    else:
        totals, title = log.summary(), "Audit summary (all runs)"

    if not totals or totals.get("total_runs", 0) == 0:
        console.print("No audit runs recorded in this window.")
        return

    table = Table(title=title)
    table.add_column("metric", style="cyan")
    table.add_column("value", justify="right")
    for key in [
        "total_runs",
        "posts_fetched",
        "new_posts",
        "duplicates_skipped",
        "emails_sent",
    ]:
        table.add_row(key, str(totals.get(key, 0)))
    console.print(table)

    anomalies = log.anomaly_flags_summary()
    if anomalies:
        console.print("[bold]Anomaly flags:[/bold]")
        for flag, count in sorted(anomalies.items()):
            console.print(f"  [red]{flag}[/red]: {count}")


@app.command(name="approve-policy")
def approve_policy() -> None:
    """Approve the current config as the policy baseline (human-over-the-loop).

    Required after changing EMAIL_TO, the monitored account, the source provider,
    dedupe/rate-limit settings, or replies/reposts inclusion.
    """
    from .oversight import evaluate_policy

    config = load_config()
    store = DedupeStore(config.database_path)
    decision = evaluate_policy(config, store, approve=True)
    if decision.bootstrap:
        console.print("[green]Policy baseline established.[/green]")
    elif decision.changes:
        console.print("[green]Approved config changes:[/green]")
        for change in decision.changes:
            console.print(f"  - {change}")
    else:
        console.print("[green]Policy approved (no changes from baseline).[/green]")


@config_app.command("doctor")
def config_doctor() -> None:
    """Diagnose notification config and show which channel will be selected.

    Secrets (SMTP_PASSWORD, X_BEARER_TOKEN) are reported only as set/missing —
    their values are NEVER printed.
    """
    config = load_config()
    env_path = PROJECT_ROOT / ".env"

    def mark(present: bool) -> str:
        return "[green]set[/green]" if present else "[red]missing[/red]"

    found = "found" if env_path.exists() else "[red]NOT FOUND[/red]"
    console.print(f"[bold].env:[/bold] {found} ({env_path})")
    console.print("")
    console.print("[bold]Config[/bold] (secrets shown as set/missing only):")
    console.print(f"  NOTIFICATION_MODE     = {config.notification_mode}")
    console.print(f"  SMTP_HOST             = {config.smtp_host or '(missing)'}")
    console.print(f"  SMTP_PORT             = {config.smtp_port}")
    console.print(f"  SMTP_USERNAME         = {config.smtp_username or '(missing)'}")
    console.print(f"  SMTP_PASSWORD         = {mark(config.smtp_password is not None)}")
    console.print(f"  EMAIL_FROM            = {config.email_from or '(missing)'}")
    console.print(f"  EMAIL_TO              = {config.email_to}")
    console.print(f"  X_BEARER_TOKEN        = {mark(config.x_bearer_token is not None)}")
    console.print(f"  DEEDY_EMAIL_ACTIVATED = {email_activated()}")

    smtp_ready = all([config.smtp_host, config.smtp_username, config.smtp_password])
    console.print("")
    console.print("[bold]Notification selection[/bold]:")
    console.print(f"  smtp_ready            = {smtp_ready}")
    console.print(f"  email_activated       = {email_activated()}")

    notifier = build_notifier(config)
    if isinstance(notifier, EmailNotifier):
        console.print("  [green]-> EMAIL (SMTP) will be used[/green]")
    else:
        reason = getattr(notifier, "reason", None) or "console mode is selected"
        console.print(f"  [yellow]-> CONSOLE fallback[/yellow]: {reason}")


if __name__ == "__main__":
    app()
