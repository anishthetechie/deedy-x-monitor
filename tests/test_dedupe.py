"""Tests for the SQLite dedupe/state store."""

from __future__ import annotations

from deedy_monitor.models import DetectedPost
from deedy_monitor.state import DedupeStore


def test_unseen_post_is_new(store: DedupeStore, sample_post: DetectedPost):
    assert not store.has_seen(sample_post)
    assert store.filter_new([sample_post]) == [sample_post]


def test_mark_notified_prevents_redelivery(store: DedupeStore, sample_post: DetectedPost):
    store.mark_notified(sample_post)
    assert store.is_notified(sample_post)
    assert store.filter_new([sample_post]) == []


def test_record_seen_is_idempotent(store: DedupeStore, sample_post: DetectedPost):
    store.record_seen(sample_post)
    store.record_seen(sample_post)
    assert store.count_seen() == 1
    # Recorded-but-not-notified posts are still "new" for notification purposes.
    assert store.filter_new([sample_post]) == [sample_post]


def test_latest_seen_post_id(store: DedupeStore, sample_post: DetectedPost):
    assert store.latest_seen_post_id("deedydas") is None
    store.record_seen(sample_post)
    assert store.latest_seen_post_id("deedydas") == sample_post.post_id


def test_never_notify_twice(store: DedupeStore, sample_post: DetectedPost):
    first = store.filter_new([sample_post])
    for p in first:
        store.mark_notified(p)
    second = store.filter_new([sample_post])
    assert first == [sample_post]
    assert second == []


def test_first_new_post_is_saved_with_all_fields(store: DedupeStore, sample_post: DetectedPost):
    post = sample_post.model_copy(
        update={"tags": ["ai", "startups"], "signal": "high", "post_type": "original"}
    )
    store.record_seen(post)

    row = store.get_seen(post)
    assert row is not None
    assert row["source"] == post.source
    assert row["post_id"] == post.post_id
    assert row["account_handle"] == post.account_handle
    assert row["text"] == post.text
    assert row["url"] == post.url
    assert row["created_at"] == post.created_at.isoformat()
    assert row["post_type"] == "original"
    assert row["tags"] == ["ai", "startups"]
    assert row["signal"] == "high"
    assert row["raw_payload_hash"] == post.raw_payload_hash
    assert row["first_seen_at"]  # set on insert
    assert row["notified"] == 0
    assert row["notified_at"] is None  # not notified yet


def test_source_post_id_uniqueness(store: DedupeStore, sample_post: DetectedPost):
    # Same source+post_id but different text/url must NOT create a second row.
    store.record_seen(sample_post)
    twin = sample_post.model_copy(update={"text": "edited later", "url": "https://x.com/other"})
    store.record_seen(twin)
    assert store.count_seen() == 1
    # The first-write wins (INSERT OR IGNORE); the duplicate is dropped.
    assert store.get_seen(sample_post)["text"] == sample_post.text


def test_notified_at_set_only_when_marked(store: DedupeStore, sample_post: DetectedPost):
    store.record_seen(sample_post)
    assert store.get_seen(sample_post)["notified_at"] is None
    store.mark_notified(sample_post)
    row = store.get_seen(sample_post)
    assert row["notified"] == 1
    assert row["notified_at"] is not None
