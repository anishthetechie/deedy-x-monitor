"""Mocked tests for the official X API v2 source adapter.

All HTTP is mocked with ``httpx.MockTransport`` — no network access. Covers
user-ID resolution + caching, field/exclude params, normalization, and every
required error path (missing token, rate limit, timeout, invalid user, empty
response, malformed payload).
"""

from __future__ import annotations

import httpx
import pytest

from deedy_monitor.models import AccountConfig, AppConfig
from deedy_monitor.sources.x_api import XSource

# --- fixtures / helpers ------------------------------------------------------

USER_OK = {"data": {"id": "42", "name": "Deedy Das", "username": "deedydas"}}
USER_INVALID = {
    "errors": [{"detail": "Could not find user with username [nope].", "title": "Not Found"}]
}

TWEETS_OK = {
    "data": [
        {
            "id": "100",
            "text": "New open-source LLM just dropped.",
            "created_at": "2026-06-23T10:00:00.000Z",
            "author_id": "42",
            "conversation_id": "100",
            "entities": {"hashtags": [{"tag": "AI"}]},
            "public_metrics": {"like_count": 10, "retweet_count": 2},
        },
        {
            "id": "101",
            "text": "Sharing my take on this thread.",
            "created_at": "2026-06-23T11:00:00.000Z",
            "author_id": "42",
            "conversation_id": "101",
            "referenced_tweets": [{"type": "quoted", "id": "999"}],
            "public_metrics": {"like_count": 5},
        },
    ],
    "meta": {"result_count": 2, "newest_id": "101", "oldest_id": "100"},
}

TWEETS_EMPTY = {"meta": {"result_count": 0}}


def _resp(status=200, json=None, text=None, headers=None) -> httpx.Response:
    if text is not None:
        return httpx.Response(status, text=text, headers=headers or {})
    return httpx.Response(status, json=json or {}, headers=headers or {})


def _router(on_user=None, on_tweets=None):
    """Build a MockTransport handler that routes the two X endpoints."""
    calls = {"user": 0, "tweets": 0, "requests": []}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["requests"].append(request)
        path = request.url.path
        if "/by/username/" in path:
            calls["user"] += 1
            return on_user(request) if on_user else _resp(200, USER_OK)
        if path.endswith("/tweets"):
            calls["tweets"] += 1
            return on_tweets(request) if on_tweets else _resp(200, TWEETS_EMPTY)
        return _resp(404, {"errors": [{"detail": "unknown path"}]})

    return handler, calls


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _config(**overrides) -> AppConfig:
    base = {"source": "x_api", "x_bearer_token": "TEST_TOKEN", "default_handle": "deedydas"}
    base.update(overrides)
    return AppConfig(**base)


def _account(**overrides) -> AccountConfig:
    base = {"handle": "deedydas"}
    base.update(overrides)
    return AccountConfig(**base)


class FakeIdCache:
    """In-memory stand-in for the DedupeStore's id cache."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def get_author_id(self, handle: str) -> str | None:
        return self.store.get(handle.lstrip("@").lower())

    def set_author_id(self, handle: str, author_id: str) -> None:
        self.store[handle.lstrip("@").lower()] = author_id


# --- missing token -----------------------------------------------------------


def test_missing_token_fails_gracefully_without_network():
    handler, calls = _router()
    source = XSource(_config(x_bearer_token=None), client=_client(handler))
    result = source.fetch_latest(_account())
    assert result.ok is False
    assert "X_BEARER_TOKEN" in (result.error or "")
    assert calls["requests"] == []  # never hit the network


# --- happy path: resolve + fetch + normalize ---------------------------------


def test_resolves_username_then_fetches_and_normalizes():
    handler, calls = _router(on_tweets=lambda r: _resp(200, TWEETS_OK))
    source = XSource(_config(), client=_client(handler))
    result = source.fetch_latest(_account())

    assert result.ok is True
    assert calls["user"] == 1  # resolved username -> id
    assert result.fetched_count == 2

    first = result.posts[0]
    assert first.source == "x_api"
    assert first.post_id == "100"
    assert first.author_id == "42"
    assert first.account_handle == "deedydas"
    assert first.text.startswith("New open-source LLM")
    assert first.public_metrics["like_count"] == 10
    assert first.entities["hashtags"][0]["tag"] == "AI"
    assert first.raw_payload_hash


def test_canonical_post_url_format():
    handler, _ = _router(on_tweets=lambda r: _resp(200, TWEETS_OK))
    source = XSource(_config(), client=_client(handler))
    result = source.fetch_latest(_account())
    assert result.posts[0].url == "https://x.com/deedydas/status/100"


def test_quote_post_included_and_typed():
    handler, _ = _router(on_tweets=lambda r: _resp(200, TWEETS_OK))
    source = XSource(_config(), client=_client(handler))
    result = source.fetch_latest(_account())
    quote = next(p for p in result.posts if p.post_id == "101")
    assert quote.post_type == "quote"


# --- user-id preference & caching --------------------------------------------


def test_uses_configured_author_id_without_lookup():
    handler, calls = _router(on_tweets=lambda r: _resp(200, TWEETS_OK))
    source = XSource(_config(), client=_client(handler))
    result = source.fetch_latest(_account(author_id="42"))
    assert result.ok is True
    assert calls["user"] == 0  # no username lookup needed
    # tweets endpoint hit the configured id
    assert "/users/42/tweets" in str(calls["requests"][0].url)


def test_resolved_id_is_persisted_and_reused_across_calls():
    handler, calls = _router(on_tweets=lambda r: _resp(200, TWEETS_OK))
    cache = FakeIdCache()
    source = XSource(_config(), client=_client(handler), id_cache=cache)

    source.fetch_latest(_account())
    assert cache.get_author_id("deedydas") == "42"

    # Second call (fresh source, shared cache) must skip the username lookup.
    source2 = XSource(_config(), client=_client(handler), id_cache=cache)
    source2.fetch_latest(_account())
    assert calls["user"] == 1  # only the very first call resolved


def test_in_memory_cache_avoids_duplicate_lookups_same_instance():
    handler, calls = _router(on_tweets=lambda r: _resp(200, TWEETS_OK))
    source = XSource(_config(), client=_client(handler))
    source.fetch_latest(_account())
    source.fetch_latest(_account())
    assert calls["user"] == 1


# --- request parameters ------------------------------------------------------


def test_excludes_replies_and_reposts_by_default():
    captured = {}

    def on_tweets(request):
        captured["params"] = request.url.params
        return _resp(200, TWEETS_OK)

    handler, _ = _router(on_tweets=on_tweets)
    XSource(_config(), client=_client(handler)).fetch_latest(_account())
    assert captured["params"].get("exclude") == "replies,retweets"


def test_include_replies_and_reposts_flags_drop_exclude():
    captured = {}

    def on_tweets(request):
        captured["params"] = request.url.params
        return _resp(200, TWEETS_OK)

    handler, _ = _router(on_tweets=on_tweets)
    XSource(_config(), client=_client(handler)).fetch_latest(
        _account(include_replies=True, include_reposts=True)
    )
    assert "exclude" not in captured["params"]


def test_requests_required_tweet_fields():
    captured = {}

    def on_tweets(request):
        captured["params"] = request.url.params
        return _resp(200, TWEETS_OK)

    handler, _ = _router(on_tweets=on_tweets)
    XSource(_config(), client=_client(handler)).fetch_latest(_account())
    fields = set(captured["params"]["tweet.fields"].split(","))
    for required in [
        "id",
        "text",
        "created_at",
        "author_id",
        "conversation_id",
        "referenced_tweets",
        "entities",
        "public_metrics",
    ]:
        assert required in fields


def test_since_id_is_passed_through():
    captured = {}

    def on_tweets(request):
        captured["params"] = request.url.params
        return _resp(200, TWEETS_OK)

    handler, _ = _router(on_tweets=on_tweets)
    XSource(_config(), client=_client(handler)).fetch_latest(_account(), since_id="100")
    assert captured["params"].get("since_id") == "100"


def test_max_results_is_clamped_into_valid_range():
    captured = {}

    def on_tweets(request):
        captured["params"] = request.url.params
        return _resp(200, TWEETS_OK)

    handler, _ = _router(on_tweets=on_tweets)
    XSource(_config(), client=_client(handler)).fetch_latest(_account(), limit=1)
    assert int(captured["params"]["max_results"]) >= 5


# --- error paths -------------------------------------------------------------


def test_rate_limit_is_reported_not_retried():
    headers = {"x-rate-limit-reset": "1750000000"}

    def on_tweets(request):
        return _resp(429, {"title": "Too Many Requests"}, headers=headers)

    handler, _ = _router(on_tweets=on_tweets)
    result = XSource(_config(), client=_client(handler)).fetch_latest(_account(author_id="42"))
    assert result.ok is False
    assert result.rate_limited is True
    assert "rate limit" in (result.error or "").lower()


def test_network_timeout_is_handled():
    def on_tweets(request):
        raise httpx.ReadTimeout("timed out", request=request)

    handler, _ = _router(on_tweets=on_tweets)
    result = XSource(_config(), client=_client(handler)).fetch_latest(_account(author_id="42"))
    assert result.ok is False
    assert "timed out" in (result.error or "").lower()


def test_invalid_user_is_handled():
    def on_user(request):
        return _resp(200, USER_INVALID)

    handler, calls = _router(on_user=on_user)
    result = XSource(_config(), client=_client(handler)).fetch_latest(_account(handle="nope"))
    assert result.ok is False
    assert "invalid x user" in (result.error or "").lower()
    assert calls["tweets"] == 0  # never reached the tweets endpoint


def test_empty_response_returns_no_posts():
    handler, _ = _router(on_tweets=lambda r: _resp(200, TWEETS_EMPTY))
    result = XSource(_config(), client=_client(handler)).fetch_latest(_account(author_id="42"))
    assert result.ok is True
    assert result.posts == []
    assert result.fetched_count == 0


def test_malformed_json_payload_is_handled():
    def on_tweets(request):
        return _resp(200, text="this is not json")

    handler, _ = _router(on_tweets=on_tweets)
    result = XSource(_config(), client=_client(handler)).fetch_latest(_account(author_id="42"))
    assert result.ok is False
    assert "json" in (result.error or "").lower()


def test_malformed_data_shape_is_handled():
    def on_tweets(request):
        return _resp(200, {"data": "not-a-list"})

    handler, _ = _router(on_tweets=on_tweets)
    result = XSource(_config(), client=_client(handler)).fetch_latest(_account(author_id="42"))
    assert result.ok is False
    assert "malformed" in (result.error or "").lower()


def test_one_bad_record_does_not_drop_the_batch():
    payload = {
        "data": [
            {"id": "100", "text": "good", "created_at": "2026-06-23T10:00:00.000Z"},
            {"text": "missing id — unprocessable"},
        ],
        "meta": {"result_count": 2},
    }

    handler, _ = _router(on_tweets=lambda r: _resp(200, payload))
    result = XSource(_config(), client=_client(handler)).fetch_latest(_account(author_id="42"))
    assert result.ok is True
    assert [p.post_id for p in result.posts] == ["100"]  # good post kept, bad skipped


def test_auth_error_is_handled():
    def on_tweets(request):
        return _resp(401, {"title": "Unauthorized"})

    handler, _ = _router(on_tweets=on_tweets)
    result = XSource(_config(), client=_client(handler)).fetch_latest(_account(author_id="42"))
    assert result.ok is False
    assert "auth" in (result.error or "").lower()


# --- compliance: the source never notifies -----------------------------------


def test_source_returns_only_a_source_result():
    handler, _ = _router(on_tweets=lambda r: _resp(200, TWEETS_OK))
    result = XSource(_config(), client=_client(handler)).fetch_latest(_account())
    # The adapter's sole output is fetched data; it exposes no notify hook.
    assert result.__class__.__name__ == "SourceResult"
    assert not hasattr(XSource, "send")
    assert not hasattr(XSource, "notify")


@pytest.mark.parametrize("status", [500, 503])
def test_server_errors_are_reported(status):
    def on_tweets(request):
        return _resp(status, {"title": "server error"})

    handler, _ = _router(on_tweets=on_tweets)
    result = XSource(_config(), client=_client(handler)).fetch_latest(_account(author_id="42"))
    assert result.ok is False
    assert str(status) in (result.error or "")
