"""Official X API v2 source adapter.

Fetches the latest posts authored by a configured account (default @deedydas)
using the official X API v2 endpoints:

  - GET /2/users/by/username/{username}   (resolve handle -> user id)
  - GET /2/users/{id}/tweets              (latest authored posts)

Compliance: official API only. No scraping, browser automation, cookies, or
rate-limit bypassing. The bearer token is never logged. The adapter only
fetches and normalizes; it never notifies, dedupes, or classifies.

User-ID resolution is cached (in-memory for the run, and optionally persisted
via an ``id_cache`` so subsequent runs skip the username lookup).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ..models import AccountConfig, AppConfig, DetectedPost, PostType, SourceResult
from .base import SourceAdapter

# Official X API v2 endpoints.
X_API_BASE = "https://api.twitter.com/2"
USER_LOOKUP_URL = f"{X_API_BASE}/users/by/username/{{username}}"
USER_TWEETS_URL = f"{X_API_BASE}/users/{{user_id}}/tweets"

# Tweet fields requested for each post (id + text are always returned).
TWEET_FIELDS = [
    "id",
    "text",
    "created_at",
    "author_id",
    "conversation_id",
    "referenced_tweets",
    "entities",
    "public_metrics",
]

DEFAULT_TIMEOUT_SECONDS = 10.0
# X API v2 requires max_results in [5, 100].
MIN_MAX_RESULTS = 5
MAX_MAX_RESULTS = 100


class UserIdCache(Protocol):
    """Anything that can persist a resolved handle -> user id mapping."""

    def get_author_id(self, handle: str) -> str | None: ...
    def set_author_id(self, handle: str, author_id: str) -> None: ...


class XApiError(Exception):
    """Internal control-flow error carrying a user-facing message."""

    def __init__(self, message: str, *, rate_limited: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.rate_limited = rate_limited


class _RetryableHTTP(Exception):
    """Raised for transient (5xx) responses so they are retried, not 429s."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"server error {status_code}")
        self.status_code = status_code


class XSource(SourceAdapter):
    """Fetches posts via the official X API v2."""

    kind = "x_api"

    def __init__(
        self,
        config: AppConfig,
        client: httpx.Client | None = None,
        id_cache: UserIdCache | None = None,
    ) -> None:
        super().__init__(config)
        self._bearer = config.x_bearer_token
        self._client = client  # injected client (tests); otherwise built per fetch
        self._id_cache = id_cache
        self._resolved: dict[str, str] = {}  # in-memory cache for this run

    # -- public API -----------------------------------------------------------

    def fetch_latest(
        self,
        account: AccountConfig,
        since_id: str | None = None,
        limit: int | None = None,
    ) -> SourceResult:
        if not self._bearer:
            return SourceResult.failure(
                "x_api",
                account.handle,
                "X_BEARER_TOKEN is not set. Add it to your .env to enable live X API "
                "fetching, or run with the fixture source (DEEDY_SOURCE=fixture) for "
                "dry-runs and tests.",
            )

        client = self._client or self._build_client()
        owns_client = self._client is None
        try:
            user_id = self._resolve_user_id(client, account)
            posts = self._fetch_tweets(client, account, user_id, since_id, limit)
            return SourceResult(
                source="x_api",
                account_handle=account.handle,
                posts=posts,
                ok=True,
                fetched_count=len(posts),
            )
        except XApiError as exc:
            return SourceResult(
                source="x_api",
                account_handle=account.handle,
                ok=False,
                error=exc.message,
                rate_limited=exc.rate_limited,
            )
        except _RetryableHTTP as exc:
            return SourceResult.failure(
                "x_api",
                account.handle,
                f"X API error {exc.status_code} after retries. Try again later.",
            )
        except httpx.TimeoutException:
            return SourceResult.failure(
                "x_api", account.handle, "X API request timed out. Try again later."
            )
        except httpx.TransportError as exc:
            return SourceResult.failure(
                "x_api", account.handle, f"Network error contacting X API: {exc}"
            )
        finally:
            if owns_client:
                client.close()

    # -- user id resolution ---------------------------------------------------

    def _resolve_user_id(self, client: httpx.Client, account: AccountConfig) -> str:
        """Resolve and cache the user id for ``account``.

        Precedence: explicit config -> in-memory -> persistent cache -> API.
        """
        handle = account.handle.lstrip("@")

        if account.author_id:
            return account.author_id
        if handle.lower() in self._resolved:
            return self._resolved[handle.lower()]
        if self._id_cache is not None:
            cached = self._id_cache.get_author_id(handle)
            if cached:
                self._resolved[handle.lower()] = cached
                return cached

        user_id = self._lookup_user_id(client, handle)
        self._resolved[handle.lower()] = user_id
        if self._id_cache is not None:
            self._id_cache.set_author_id(handle, user_id)
        return user_id

    def _lookup_user_id(self, client: httpx.Client, handle: str) -> str:
        resp = self._get(client, USER_LOOKUP_URL.format(username=handle), params={})
        self._raise_for_status(resp, context=f"resolving @{handle}")
        data = self._json(resp)
        user = data.get("data")
        if not user or not user.get("id"):
            # X returns 200 with an "errors" array for unknown usernames.
            detail = self._first_error_detail(data) or "user not found"
            raise XApiError(f"Invalid X user @{handle}: {detail}")
        return str(user["id"])

    # -- tweet fetching -------------------------------------------------------

    def _fetch_tweets(
        self,
        client: httpx.Client,
        account: AccountConfig,
        user_id: str,
        since_id: str | None,
        limit: int | None,
    ) -> list[DetectedPost]:
        params = self._tweet_params(account, since_id, limit)
        resp = self._get(client, USER_TWEETS_URL.format(user_id=user_id), params=params)
        self._raise_for_status(resp, context=f"fetching posts for user {user_id}")
        data = self._json(resp)

        # Empty result: X returns meta.result_count == 0 and omits "data".
        tweets = data.get("data")
        if not tweets:
            return []
        if not isinstance(tweets, list):
            raise XApiError("Malformed X API payload: 'data' is not a list.")

        handle = account.handle.lstrip("@")
        posts: list[DetectedPost] = []
        for raw in tweets:
            post = self._normalize(raw, handle, user_id)
            if post is not None:
                posts.append(post)
        return posts

    def _tweet_params(
        self, account: AccountConfig, since_id: str | None, limit: int | None
    ) -> dict[str, Any]:
        cap = limit or self.config.max_posts_fetched_per_run
        max_results = max(MIN_MAX_RESULTS, min(cap, MAX_MAX_RESULTS))

        # Exclude replies and retweets (reposts) at the API level by default.
        # Quote posts are NOT retweets, so they remain included.
        exclude: list[str] = []
        if not account.include_replies:
            exclude.append("replies")
        if not account.include_reposts:
            exclude.append("retweets")

        params: dict[str, Any] = {
            "max_results": max_results,
            "tweet.fields": ",".join(TWEET_FIELDS),
        }
        if exclude:
            params["exclude"] = ",".join(exclude)
        if since_id:
            params["since_id"] = since_id
        return params

    # -- normalization --------------------------------------------------------

    def _normalize(
        self, raw: dict[str, Any], handle: str, user_id: str
    ) -> DetectedPost | None:
        try:
            post_id = str(raw["id"])
            text = raw.get("text", "")
            created_at = self._parse_dt(raw.get("created_at"))
        except (KeyError, TypeError, ValueError):
            # Skip a single unprocessable record (e.g. missing id / bad date)
            # rather than dropping the whole batch and missing good posts.
            return None

        return DetectedPost(
            source="x_api",
            account_handle=handle,
            author_id=str(raw.get("author_id") or user_id),
            post_id=post_id,
            text=text,
            url=f"https://x.com/{handle}/status/{post_id}",
            created_at=created_at,
            post_type=self._post_type(raw),
            public_metrics=raw.get("public_metrics", {}) or {},
            entities=raw.get("entities", {}) or {},
            raw_payload_hash=self.hash_payload(raw),
            raw_payload_json=raw,
        )

    @staticmethod
    def _post_type(raw: dict[str, Any]) -> PostType:
        refs = raw.get("referenced_tweets") or []
        types = {r.get("type") for r in refs if isinstance(r, dict)}
        if "retweeted" in types:
            return "repost"
        if "replied_to" in types:
            return "reply"
        if "quoted" in types:
            return "quote"
        return "original"

    @staticmethod
    def _parse_dt(value: str | None) -> datetime:
        if not value:
            return datetime.now(tz=UTC)
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    # -- HTTP plumbing --------------------------------------------------------

    def _build_client(self) -> httpx.Client:
        return httpx.Client(
            timeout=httpx.Timeout(DEFAULT_TIMEOUT_SECONDS),
            headers=self._auth_headers(self._bearer or ""),
        )

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.25, max=2),
        retry=retry_if_exception_type((httpx.TransportError, _RetryableHTTP)),
    )
    def _get(
        self, client: httpx.Client, url: str, params: dict[str, Any]
    ) -> httpx.Response:
        """GET with bounded retries on transient failures.

        Retries transport errors (timeouts/network) and transient 5xx responses.
        Rate limits (429) are deliberately NOT retried, to avoid bypassing limits.
        """
        resp = client.get(url, params=params)
        if resp.status_code >= 500:
            raise _RetryableHTTP(resp.status_code)
        return resp

    def _raise_for_status(self, resp: httpx.Response, *, context: str) -> None:
        code = resp.status_code
        if code == 200:
            return
        if code == 429:
            reset = resp.headers.get("x-rate-limit-reset")
            extra = f" (limit resets at {reset})" if reset else ""
            raise XApiError(
                f"X API rate limit hit while {context}.{extra} Backing off; "
                "no retry this run.",
                rate_limited=True,
            )
        if code in (401, 403):
            raise XApiError(
                f"X API auth error ({code}) while {context}. Check X_BEARER_TOKEN "
                "and access level."
            )
        if code == 404:
            raise XApiError(f"X API returned 404 while {context} (resource not found).")
        raise XApiError(f"X API error {code} while {context}.")

    @staticmethod
    def _json(resp: httpx.Response) -> dict[str, Any]:
        try:
            data = resp.json()
        except ValueError as exc:
            raise XApiError(f"Malformed X API response (invalid JSON): {exc}") from exc
        if not isinstance(data, dict):
            raise XApiError("Malformed X API response (expected a JSON object).")
        return data

    @staticmethod
    def _first_error_detail(data: dict[str, Any]) -> str | None:
        errors = data.get("errors")
        if isinstance(errors, list) and errors:
            first = errors[0]
            if isinstance(first, dict):
                return first.get("detail") or first.get("title")
        return None

    @staticmethod
    def _auth_headers(bearer: str) -> dict[str, str]:
        """Build auth headers. The token value is never logged."""
        return {"Authorization": f"Bearer {bearer}"}
