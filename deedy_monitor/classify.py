"""Deterministic classification layer.

Tags posts by topic and assigns a signal level using simple, deterministic
keyword/structure rules — no LLM is called by default (per the constitution:
deterministic before LLM). Classification must never block notification: the
``safe_classify`` wrapper guarantees that any failure degrades to
``Signal: unclassified`` and the email still sends.
"""

from __future__ import annotations

from .models import ClassificationResult, DetectedPost, SignalLevel, TopicTag

# ----------------------------------------------------------------------------
# Topic tagging
# ----------------------------------------------------------------------------

# Topic -> keyword rules. Matched against lowercased post text.
TOPIC_KEYWORDS: dict[TopicTag, list[str]] = {
    "ai": [
        "ai", "llm", "llms", "gpt", "model", "machine learning", "ml", "agent",
        "agents", "neural", "openai", "anthropic", "deep learning", "inference",
    ],
    "startups": [
        "startup", "startups", "founder", "founders", "seed round", "yc",
        "y combinator", "mvp", "product", "bootstrapped",
    ],
    "venture_capital": [
        "vc", "venture", "investor", "investors", "fund", "funding", "fundraising",
        "raised", "valuation", "term sheet", "seed round", "series a",
    ],
    "career": [
        "career", "job", "jobs", "hiring", "interview", "resume", "salary",
        "promotion", "career advice",
    ],
    "immigration": [
        "immigration", "visa", "h-1b", "h1b", "green card", "opt", "f-1", "uscis",
    ],
    "india": ["india", "indian", "bangalore", "bengaluru", "delhi", "mumbai", "iit"],
    "tech": ["tech", "software", "compute", "chip", "engineering", "code", "data"],
    "personal": [
        "grateful", "family", "personal", "reflecting", "my journey", "thank you",
    ],
}

# ----------------------------------------------------------------------------
# Signal scoring
# ----------------------------------------------------------------------------

# Topics that are inherently high-signal for this principal.
HIGH_SIGNAL_TAGS: set[TopicTag] = {
    "ai", "startups", "venture_capital", "career", "immigration", "india",
}

# Action/announcement language that marks a high-signal post.
HIGH_SIGNAL_KEYWORDS = [
    "breaking", "announcing", "announced", "launched", "launching", "just closed",
    "excited to announce", "raised", "raising", "acquired", "shipping", "fundraising",
    "hiring", "we're hiring", "now hiring",
]

# Market shifts + practical advice (high-signal per the principal's examples).
INSIGHT_KEYWORDS = [
    "market", "shift", "trend", "disrupt", "paradigm", "the next decade",
    "future of", "how to", "how i", "advice", "lesson", "lessons", "reminder",
    "pro tip", "you should", "here's how", "takeaway",
]

# Long-form thread markers.
THREAD_MARKERS = ["thread", "a thread", "1/", "(1/", "🧵"]

# Casual/low-signal markers.
LOW_SIGNAL_MARKERS = [
    "lol", "lmao", "lmfao", "rofl", "haha", "hahaha", "jk", "meme", "memes",
]

LONG_FORM_CHARS = 240
HIGH_SIGNAL_LIKE_THRESHOLD = 2000
CASUAL_REPLY_CHARS = 80
SHORT_ONELINER_CHARS = 60


def _kw_in(keyword: str, lowered_text: str) -> bool:
    """Containment check. Short tokens (<= 3 chars) match on word boundaries only."""
    if " " in keyword or len(keyword) > 3:
        return keyword in lowered_text
    # For very short tokens like "ai", "ml", "vc", "jk" require word boundaries.
    padded = f" {lowered_text.replace(',', ' ').replace('.', ' ')} "
    return f" {keyword} " in padded


def _topic_tags(text: str) -> list[TopicTag]:
    lowered = text.lower()
    tags: list[TopicTag] = []
    for tag, keywords in TOPIC_KEYWORDS.items():
        if any(_kw_in(kw, lowered) for kw in keywords):
            tags.append(tag)
    return tags


def _has_external_link(post: DetectedPost, lowered: str) -> bool:
    urls = post.entities.get("urls") if isinstance(post.entities, dict) else None
    return bool(urls) or "http" in lowered


def _is_high(post: DetectedPost, tags: list[TopicTag], lowered: str) -> bool:
    if any(_kw_in(kw, lowered) for kw in HIGH_SIGNAL_KEYWORDS):
        return True
    if any(t in HIGH_SIGNAL_TAGS for t in tags):
        return True
    if len(post.text.strip()) >= LONG_FORM_CHARS:  # long-form thread
        return True
    if any(_kw_in(m, lowered) for m in THREAD_MARKERS):
        return True
    if any(_kw_in(kw, lowered) for kw in INSIGHT_KEYWORDS):  # market shift / advice
        return True
    if _has_external_link(post, lowered):  # essays / opportunities
        return True
    like_count = post.public_metrics.get("like_count", 0) or 0
    return isinstance(like_count, int) and like_count >= HIGH_SIGNAL_LIKE_THRESHOLD


def _is_low(post: DetectedPost, tags: list[TopicTag], lowered: str) -> bool:
    length = len(post.text.strip())
    if any(_kw_in(m, lowered) for m in LOW_SIGNAL_MARKERS):  # jokes / memes
        return True
    if post.post_type == "reply" and length <= CASUAL_REPLY_CHARS:  # casual reply
        return True
    if "personal" in tags and length <= SHORT_ONELINER_CHARS:  # personal one-liner
        return True
    return False


def _signal_level(post: DetectedPost, tags: list[TopicTag]) -> SignalLevel:
    """High takes precedence over low; default is normal."""
    lowered = post.text.lower()
    if _is_high(post, tags, lowered):
        return "high"
    if _is_low(post, tags, lowered):
        return "low"
    return "normal"


def _why_it_matters(tags: list[TopicTag], signal: SignalLevel) -> str:
    topic_str = ", ".join(t.replace("_", " ") for t in tags if t != "other")
    if not topic_str:
        return "New post from the monitored account."
    if signal == "high":
        return f"High-signal post about {topic_str}."
    if signal == "low":
        return f"Low-signal post about {topic_str}."
    return f"New post about {topic_str}."


def classify_post(post: DetectedPost) -> ClassificationResult:
    """Classify a single post deterministically."""
    tags = _topic_tags(post.text) or ["other"]
    signal = _signal_level(post, tags)
    return ClassificationResult(
        post_id=post.post_id,
        tags=tags,
        signal=signal,
        why_it_matters=_why_it_matters(tags, signal),
        method="deterministic",
    )


def apply_classification(post: DetectedPost) -> DetectedPost:
    """Return a copy of ``post`` enriched with its classification."""
    result = classify_post(post)
    return post.model_copy(
        update={
            "tags": result.tags,
            "signal": result.signal,
            "why_it_matters": result.why_it_matters,
        }
    )


def safe_classify(post: DetectedPost) -> DetectedPost:
    """Classify without ever raising.

    Classification must not block notification. On any failure the post is
    returned with ``signal='unclassified'`` so the email still sends.
    """
    try:
        return apply_classification(post)
    except Exception:  # noqa: BLE001 - never let classification break a run
        return post.model_copy(
            update={"signal": "unclassified", "why_it_matters": None}
        )
