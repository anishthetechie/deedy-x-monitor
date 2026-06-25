"""Tests for the deterministic classification layer."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from deedy_monitor.classify import apply_classification, classify_post, safe_classify
from deedy_monitor.models import DetectedPost


def _post(text: str, metrics: dict | None = None, **overrides) -> DetectedPost:
    base = {
        "source": "fixture",
        "account_handle": "deedydas",
        "post_id": "1",
        "text": text,
        "url": "https://x.com/deedydas/status/1",
        "created_at": datetime(2026, 6, 23, tzinfo=UTC),
        "public_metrics": metrics or {},
        "raw_payload_hash": "h",
    }
    base.update(overrides)
    return DetectedPost(**base)


def test_ai_topic_detected():
    result = classify_post(_post("New LLM model beats GPT-4 on benchmarks"))
    assert "ai" in result.tags


def test_immigration_topic_detected():
    result = classify_post(_post("Updates on H-1B visa and OPT for F-1 students"))
    assert "immigration" in result.tags


def test_untagged_post_is_other():
    result = classify_post(_post("Good morning everyone"))
    assert result.tags == ["other"]


def test_high_signal_keyword():
    result = classify_post(_post("Announcing our new product launch"))
    assert result.signal == "high"


def test_high_signal_by_likes():
    result = classify_post(_post("a normal post", metrics={"like_count": 5000}))
    assert result.signal == "high"


def test_normal_signal_default():
    result = classify_post(_post("just some thoughts", metrics={"like_count": 5}))
    assert result.signal == "normal"


def test_why_it_matters_present():
    result = classify_post(_post("New LLM dropped"))
    assert result.why_it_matters


def test_apply_classification_enriches_post():
    enriched = apply_classification(_post("seed round closed for our startup"))
    assert enriched.tags
    assert enriched.why_it_matters
    # Original immutable input is not mutated; a copy is returned.
    assert isinstance(enriched, DetectedPost)


def test_short_token_word_boundary():
    # "ai" should not match inside "rain" / "said"; whole-word only.
    result = classify_post(_post("it said the rain was heavy"))
    assert "ai" not in result.tags


# --- topic tag coverage ------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected_tag",
    [
        ("New LLM model from OpenAI is incredible", "ai"),
        ("A founder building a startup from scratch", "startups"),
        ("We raised a venture round from top investors", "venture_capital"),
        ("Now hiring for a senior job opening", "career"),
        ("Latest H-1B visa lottery results are out", "immigration"),
        ("Reporting live from Bangalore, India", "india"),
        ("New software engineering tools for compute", "tech"),
        ("So grateful for my family today", "personal"),
        ("The weather is lovely this morning", "other"),
    ],
)
def test_topic_tags(text, expected_tag):
    assert expected_tag in classify_post(_post(text)).tags


# --- high-signal examples ----------------------------------------------------


@pytest.mark.parametrize(
    "post",
    [
        _post("Building autonomous AI agents that plan and act"),
        _post("LLMs are reshaping how we write software"),
        _post("Our startup just hit a major milestone"),
        _post("We raised our seed round this week"),
        _post("We're hiring backend engineers, apply now"),
        _post("H-1B visa lottery results just dropped"),
        _post("Career advice: always negotiate your offer"),
        _post("India's tech ecosystem is booming"),
        _post("The market is shifting toward smaller, cheaper models"),
        _post("How to ace your system design interview"),
        _post("x" * 260),  # long-form thread
        _post("Must-read essay", entities={"urls": ["https://example.com/essay"]}),
        _post("quiet note", metrics={"like_count": 5000}),  # high engagement
    ],
)
def test_high_signal_examples(post):
    assert classify_post(post).signal == "high"


# --- low-signal examples -----------------------------------------------------


@pytest.mark.parametrize(
    "post",
    [
        _post("lol that's hilarious"),  # short joke
        _post("yeah totally agree", post_type="reply"),  # casual reply
        _post("this meme is pure gold"),  # meme
        _post("feeling grateful today"),  # personal one-liner
    ],
)
def test_low_signal_examples(post):
    assert classify_post(post).signal == "low"


def test_normal_signal_for_neutral_post():
    post = _post("Had a decent cup of coffee before the morning standup")
    assert classify_post(post).signal == "normal"


# --- determinism -------------------------------------------------------------


def test_classification_is_deterministic():
    post = _post("New LLM model that helps startups raise venture funding")
    first = classify_post(post)
    second = classify_post(post)
    assert first.tags == second.tags
    assert first.signal == second.signal
    assert first.why_it_matters == second.why_it_matters


# --- failure handling --------------------------------------------------------


def test_safe_classify_returns_unclassified_on_failure(monkeypatch):
    def boom(_post):
        raise RuntimeError("classifier exploded")

    monkeypatch.setattr("deedy_monitor.classify.classify_post", boom)
    result = safe_classify(_post("New LLM dropped"))
    assert result.signal == "unclassified"
    assert result.why_it_matters is None
    # The post itself is preserved so the email can still send.
    assert result.text == "New LLM dropped"
    assert result.url == "https://x.com/deedydas/status/1"


def test_safe_classify_normal_path_matches_apply():
    post = _post("We raised a seed round for our AI startup")
    assert safe_classify(post).signal == apply_classification(post).signal
