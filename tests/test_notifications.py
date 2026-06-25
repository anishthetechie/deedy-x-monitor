"""Tests for the email-primary notification layer (mocked SMTP)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from deedy_monitor.audit import AuditLog
from deedy_monitor.models import AppConfig, DetectedPost, NotificationTarget
from deedy_monitor.notifications import build_notifier
from deedy_monitor.notifications.console import ConsoleNotifier
from deedy_monitor.notifications.email_smtp import EmailNotifier
from deedy_monitor.pipeline import RunOptions, run_check
from deedy_monitor.state import DedupeStore

SECRET_PW = "S3cr3t-SMTP-Passw0rd!"


# --- helpers -----------------------------------------------------------------


def _post(signal="normal", tags=None, **overrides) -> DetectedPost:
    base = {
        "source": "fixture",
        "account_handle": "deedydas",
        "post_id": "123",
        "text": "New open-source LLM beats GPT-4. Big deal for startups.",
        "url": "https://x.com/deedydas/status/123",
        "created_at": datetime(2026, 6, 23, 12, 0, tzinfo=UTC),
        "post_type": "original",
        "tags": tags if tags is not None else ["ai", "startups"],
        "signal": signal,
        "why_it_matters": "High-signal post about ai, startups.",
        "raw_payload_hash": "h",
    }
    base.update(overrides)
    return DetectedPost(**base)


def _email_config(**overrides) -> AppConfig:
    base = {
        "notification_mode": "email",
        "smtp_host": "smtp.example.com",
        "smtp_port": 587,
        "smtp_username": "bot@example.com",
        "smtp_password": SECRET_PW,  # validated -> SecretStr
        "email_from": "bot@example.com",
        "email_to": "anish.lotake@utexas.edu",
    }
    base.update(overrides)
    return AppConfig(**base)


class FakeSMTP:
    """Records SMTP interactions instead of touching the network."""

    instances: list[FakeSMTP] = []
    fail_on: str | None = None  # "login" | "send" to simulate failures

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.timeout = host, port, timeout
        self.started_tls = False
        self.login_args = None
        self.sent_messages = []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.started_tls = True

    def login(self, user, password):
        self.login_args = (user, password)
        if FakeSMTP.fail_on == "login":
            raise RuntimeError("auth rejected by server")

    def send_message(self, msg):
        if FakeSMTP.fail_on == "send":
            raise RuntimeError("recipient refused")
        self.sent_messages.append(msg)


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSMTP.instances = []
    FakeSMTP.fail_on = None
    monkeypatch.setattr("deedy_monitor.notifications.email_smtp.smtplib.SMTP", FakeSMTP)
    return FakeSMTP


@pytest.fixture
def activated(monkeypatch):
    monkeypatch.setenv("DEEDY_EMAIL_ACTIVATED", "true")


# --- defaults ----------------------------------------------------------------


def test_default_mode_is_email_and_recipient_is_anish():
    config = AppConfig()
    assert config.notification_mode == "email"
    assert config.email_to == "anish.lotake@utexas.edu"


# --- subject & body formatting ----------------------------------------------


def test_subject_format():
    subject = EmailNotifier.format_subject(_post(signal="high", tags=["ai", "startups"]))
    assert subject == "New @deedydas post: ai, startups — high signal"


def test_subject_uses_general_when_untagged():
    subject = EmailNotifier.format_subject(_post(tags=[]))
    assert subject == "New @deedydas post: general — normal signal"


def test_body_contains_all_required_fields():
    post = _post(signal="high")
    body = EmailNotifier.format_body(post)
    assert "New post from @deedydas" in body
    assert "New open-source LLM" in body  # text preview
    assert post.url in body
    assert post.created_at.isoformat() in body
    assert "Type:    original" in body
    assert "Tags:    ai, startups" in body
    assert "Signal:  high" in body


def test_why_it_matters_shown_for_high_signal():
    body = EmailNotifier.format_body(_post(signal="high"))
    assert "Why it matters" in body
    assert "High-signal post about ai, startups." in body


def test_long_text_is_previewed():
    body = EmailNotifier.format_body(_post(text="x" * 600))
    assert "..." in body  # truncated preview marker
    assert body.isascii()  # output stays ASCII-safe for all consoles


# --- console fallback --------------------------------------------------------


def test_fallback_to_console_when_smtp_missing(capsys):
    notifier = build_notifier(AppConfig(notification_mode="email"))  # no SMTP creds
    assert isinstance(notifier, ConsoleNotifier)
    notifier.send(_post(), NotificationTarget(email_to="anish.lotake@utexas.edu"))
    out = capsys.readouterr().out
    assert "email fallback" in out.lower()
    assert "SMTP not configured" in out


def test_fallback_to_console_when_not_activated(fake_smtp):
    # SMTP fully configured but activation not approved yet.
    notifier = build_notifier(_email_config())
    assert isinstance(notifier, ConsoleNotifier)
    assert "not yet activated" in (notifier.reason or "")


def test_email_notifier_used_when_configured_and_activated(activated):
    notifier = build_notifier(_email_config())
    assert isinstance(notifier, EmailNotifier)


# --- selection regression (console-fallback-despite-valid-config bug) --------


def _sendgrid_config(**overrides) -> AppConfig:
    base = {
        "notification_mode": "email",
        "smtp_host": "smtp.sendgrid.net",
        "smtp_port": 587,
        "smtp_username": "apikey",
        "smtp_password": SECRET_PW,
        "email_from": "verified@example.com",
        "email_to": "anish.lotake@utexas.edu",
    }
    base.update(overrides)
    return AppConfig(**base)


def test_valid_email_config_selects_smtp(activated):
    # NOTIFICATION_MODE=email + all SMTP fields + DEEDY_EMAIL_ACTIVATED=true -> SMTP.
    assert isinstance(build_notifier(_sendgrid_config()), EmailNotifier)


def test_missing_smtp_password_selects_console(activated):
    notifier = build_notifier(_sendgrid_config(smtp_password=None))
    assert isinstance(notifier, ConsoleNotifier)
    assert "SMTP not configured" in (notifier.reason or "")


def test_deactivated_selects_console(monkeypatch):
    monkeypatch.delenv("DEEDY_EMAIL_ACTIVATED", raising=False)  # DEEDY_EMAIL_ACTIVATED=false
    notifier = build_notifier(_sendgrid_config())
    assert isinstance(notifier, ConsoleNotifier)
    assert "not yet activated" in (notifier.reason or "")


# --- real send path (mocked) -------------------------------------------------


def test_email_sent_when_activated(fake_smtp, activated):
    notifier = EmailNotifier(_email_config())
    result = notifier.send(_post(), NotificationTarget(email_to="anish.lotake@utexas.edu"))
    assert result.sent is True
    assert result.channel == "email"
    assert len(fake_smtp.instances) == 1
    smtp = fake_smtp.instances[0]
    assert smtp.started_tls is True
    assert smtp.login_args[0] == "bot@example.com"
    assert smtp.login_args[1] == SECRET_PW  # real password reaches SMTP login
    assert len(smtp.sent_messages) == 1
    assert smtp.sent_messages[0]["To"] == "anish.lotake@utexas.edu"


def test_not_activated_does_not_open_connection(fake_smtp):
    # Direct construction without activation must not send (defense in depth).
    result = EmailNotifier(_email_config()).send(
        _post(), NotificationTarget(email_to="anish.lotake@utexas.edu")
    )
    assert result.sent is False
    assert "not activated" in (result.detail or "").lower()
    assert fake_smtp.instances == []


# --- send immediately for normal new posts (pipeline) ------------------------


def test_normal_new_posts_send_email_immediately(fake_smtp, activated, tmp_db):
    config = _email_config(source="fixture", database_path=tmp_db)
    store = DedupeStore(tmp_db)
    report = run_check(config, RunOptions(once=True), store=store, audit=AuditLog(tmp_db))

    # All 3 fixture originals emailed immediately, no per-email approval.
    assert report.run.emails_sent == 3
    assert len(fake_smtp.instances) == 3
    for post in report.notified_posts:
        assert store.is_notified(post) is True


# --- secrets are never logged ------------------------------------------------


def test_password_not_in_config_repr_or_dump():
    config = _email_config()
    assert SECRET_PW not in repr(config)
    assert SECRET_PW not in str(config)
    assert SECRET_PW not in str(config.model_dump())
    assert SECRET_PW not in config.model_dump_json()


def test_password_not_in_success_detail(fake_smtp, activated):
    result = EmailNotifier(_email_config()).send(
        _post(), NotificationTarget(email_to="anish.lotake@utexas.edu")
    )
    assert result.sent is True
    assert SECRET_PW not in (result.detail or "")


def test_password_not_in_failure_detail(fake_smtp, activated):
    fake_smtp.fail_on = "login"
    result = EmailNotifier(_email_config()).send(
        _post(), NotificationTarget(email_to="anish.lotake@utexas.edu")
    )
    assert result.sent is False
    assert SECRET_PW not in (result.detail or "")
    assert SECRET_PW not in str(result)


def test_password_not_in_sent_message(fake_smtp, activated):
    EmailNotifier(_email_config()).send(
        _post(), NotificationTarget(email_to="anish.lotake@utexas.edu")
    )
    msg = fake_smtp.instances[0].sent_messages[0]
    assert SECRET_PW not in msg.as_string()  # password never in the email itself
