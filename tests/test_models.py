"""Tests for the typed domain models."""

from __future__ import annotations

from deedy_monitor.models import AccountConfig, AppConfig, DetectedPost


def test_detected_post_dedupe_key(sample_post: DetectedPost):
    assert sample_post.dedupe_key == "fixture:1850000000000000099"


def test_account_config_profile_url():
    acct = AccountConfig(handle="deedydas")
    assert acct.profile_url == "https://x.com/deedydas"


def test_account_for_known_handle():
    config = AppConfig(accounts=[AccountConfig(handle="deedydas", display_name="Deedy")])
    acct = config.account_for("deedydas")
    assert acct.display_name == "Deedy"


def test_account_for_unknown_handle_returns_default():
    config = AppConfig(default_handle="deedydas", email_to="anish.lotake@utexas.edu")
    acct = config.account_for("someoneelse")
    assert acct.handle == "someoneelse"
    assert acct.email_to == "anish.lotake@utexas.edu"


def test_account_for_strips_at_sign():
    config = AppConfig(accounts=[AccountConfig(handle="deedydas")])
    acct = config.account_for("@deedydas")
    assert acct.handle == "deedydas"


def test_default_recipient_is_anish():
    assert AppConfig().email_to == "anish.lotake@utexas.edu"


def test_default_notification_mode_is_email():
    assert AppConfig().notification_mode == "email"
