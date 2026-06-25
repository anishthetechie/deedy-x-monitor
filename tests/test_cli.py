"""Tests for the Typer CLI commands.

Uses Typer's CliRunner with a monkeypatched ``load_config`` so commands run
against a temp SQLite DB and the bundled fixture source (no network, no email).
"""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from deedy_monitor.audit import AuditLog
from deedy_monitor.cli import app
from deedy_monitor.models import AccountConfig, AppConfig
from deedy_monitor.pipeline import RunReport

runner = CliRunner()


@pytest.fixture
def cli_config(tmp_db, monkeypatch):
    cfg = AppConfig(
        source="fixture",
        default_handle="deedydas",
        accounts=[AccountConfig(handle="deedydas")],
        notification_mode="console",
        database_path=tmp_db,
    )
    monkeypatch.setattr("deedy_monitor.cli.load_config", lambda: cfg)
    return cfg


def test_cli_check_dry_run_reports_summary(cli_config):
    result = runner.invoke(app, ["check", "--once", "--dry-run"])
    assert result.exit_code == 0
    assert "Run complete" in result.output


def test_cli_check_blocks_on_pending_config_change(cli_config, monkeypatch):
    audit = AuditLog(":memory:")
    run = audit.start_run("fixture", "deedydas")
    run.config_changes = ["EMAIL_TO: 'a@x.com' -> 'b@x.com'"]
    fake = RunReport(run=run, config_change_pending=True)
    monkeypatch.setattr("deedy_monitor.cli.run_check", lambda config, opts: fake)

    result = runner.invoke(app, ["check", "--once"])
    assert result.exit_code == 0
    assert "BLOCKED" in result.output
    assert "EMAIL_TO" in result.output


def test_cli_latest_lists_posts(cli_config):
    result = runner.invoke(app, ["latest"])
    assert result.exit_code == 0
    assert "deedydas" in result.output


def test_cli_test_notification_uses_console(cli_config):
    result = runner.invoke(app, ["test-notification"])
    assert result.exit_code == 0
    assert "console" in result.output.lower()


def test_cli_audit_latest_empty(cli_config):
    result = runner.invoke(app, ["audit", "latest"])
    assert result.exit_code == 0
    assert "No audit runs" in result.output


def test_cli_audit_summary_after_run(cli_config):
    runner.invoke(app, ["check", "--once", "--dry-run"])
    result = runner.invoke(app, ["audit", "summary"])
    assert result.exit_code == 0
    assert "total_runs" in result.output


def test_cli_audit_summary_period_options(cli_config):
    runner.invoke(app, ["check", "--once", "--dry-run"])
    for period in ("day", "week", "all"):
        result = runner.invoke(app, ["audit", "summary", "--period", period])
        assert result.exit_code == 0


def test_cli_approve_policy(cli_config):
    result = runner.invoke(app, ["approve-policy"])
    assert result.exit_code == 0
    assert "policy" in result.output.lower()


# --- config doctor -----------------------------------------------------------

_SECRET = "SG.super-secret-sendgrid-key"


def _doctor_config(tmp_db, **overrides) -> AppConfig:
    base = {
        "notification_mode": "email",
        "smtp_host": "smtp.sendgrid.net",
        "smtp_port": 587,
        "smtp_username": "apikey",
        "smtp_password": _SECRET,
        "email_from": "verified@example.com",
        "email_to": "anish.lotake@utexas.edu",
        "database_path": tmp_db,
    }
    base.update(overrides)
    return AppConfig(**base)


def test_config_doctor_selects_email_without_leaking_password(tmp_db, monkeypatch):
    monkeypatch.setenv("DEEDY_EMAIL_ACTIVATED", "true")
    monkeypatch.setattr("deedy_monitor.cli.load_config", lambda: _doctor_config(tmp_db))
    result = runner.invoke(app, ["config", "doctor"])
    assert result.exit_code == 0
    assert _SECRET not in result.output  # password value NEVER printed
    assert "SMTP_PASSWORD" in result.output
    assert "set" in result.output
    assert "EMAIL (SMTP) will be used" in result.output


def test_config_doctor_reports_console_fallback_when_not_activated(tmp_db, monkeypatch):
    monkeypatch.delenv("DEEDY_EMAIL_ACTIVATED", raising=False)
    monkeypatch.setattr("deedy_monitor.cli.load_config", lambda: _doctor_config(tmp_db))
    result = runner.invoke(app, ["config", "doctor"])
    assert result.exit_code == 0
    assert _SECRET not in result.output
    assert "CONSOLE fallback" in result.output


def test_config_doctor_reports_missing_password(tmp_db, monkeypatch):
    monkeypatch.setenv("DEEDY_EMAIL_ACTIVATED", "true")
    cfg = _doctor_config(tmp_db, smtp_password=None)
    monkeypatch.setattr("deedy_monitor.cli.load_config", lambda: cfg)
    result = runner.invoke(app, ["config", "doctor"])
    assert result.exit_code == 0
    assert "missing" in result.output  # SMTP_PASSWORD shown as missing
    assert "CONSOLE fallback" in result.output
