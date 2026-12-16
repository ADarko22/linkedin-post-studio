from __future__ import annotations

import html
from collections.abc import Mapping
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Literal

from linkedin_idea_to_post.domain.post import Post, PostOrigin, PostStatus
from linkedin_idea_to_post.domain.post_helpers import split_body_urls
from linkedin_idea_to_post.ui.gui.styles import ThemeColor

ORIGIN_LABELS: Mapping[PostOrigin, str] = MappingProxyType(
    {
        PostOrigin.HUMAN: "Human",
        PostOrigin.AI_DRAFT: "AI Draft",
        PostOrigin.AI_EDIT: "AI Edit",
    }
)

STATUS_LABELS: Mapping[PostStatus, str] = MappingProxyType(
    {
        PostStatus.PUBLISHED: "Published",
        PostStatus.DRAFT: "Draft",
    }
)

ORIGIN_SHORT_LABELS: Mapping[PostOrigin, str] = MappingProxyType(
    {
        PostOrigin.HUMAN: "HUMAN",
        PostOrigin.AI_DRAFT: "AI",
        PostOrigin.AI_EDIT: "AI",
    }
)

STATUS_SHORT_LABELS: Mapping[PostStatus, str] = MappingProxyType(
    {
        PostStatus.PUBLISHED: "PUB",
        PostStatus.DRAFT: "DRAFT",
    }
)


def format_created_at(post: Post) -> str:
    """Format a post's creation timestamp in UTC for detail headers."""
    return post.created_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def format_short_date(post: Post) -> str:
    """Format a post's creation date in compact YYYY-MM-DD UTC form."""
    return post.created_at.astimezone(UTC).strftime("%Y-%m-%d")


def format_trend_date(raw: str | None) -> str:
    """Normalize ISO timestamps to YYYY-MM-DD while keeping relative labels intact."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return ""
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return cleaned
    return parsed.date().isoformat()


def status_badge_color(status: PostStatus) -> str:
    """Return the semantic badge color token for a post status."""
    return ThemeColor.POSITIVE if status == PostStatus.PUBLISHED else ThemeColor.WARNING


def format_post_badge(origin: PostOrigin, status: PostStatus) -> str:
    """Format the full origin and status badge text (e.g. 'AI_DRAFT · DRAFT')."""
    return f"{origin.value} · {status.value}"


def format_post_pill_label(origin: PostOrigin, status: PostStatus) -> str:
    """Format the compact row pill text (e.g. 'AI · DRAFT' or 'HUMAN · PUB')."""
    return f"{ORIGIN_SHORT_LABELS[origin]} · {STATUS_SHORT_LABELS[status]}"


def post_short_preview(post: Post, max_chars: int = 90) -> str:
    """Compact single-line preview from post body (since Post has no title)."""
    if max_chars <= 0:
        return ""
    collapsed = " ".join(post.body.split())
    if len(collapsed) <= max_chars:
        return collapsed
    return f"{collapsed[: max_chars - 1].rstrip()}…"


def format_hashtags(post: Post) -> str:
    """Return sorted space-separated '#tag' strings for display."""
    if not post.hashtags:
        return ""
    return " ".join(
        tag if tag.startswith("#") else f"#{tag}" for tag in sorted(post.hashtags)
    )


def format_word_count(post: Post, *, compact: bool = True) -> str:
    """Format a post's word count in compact ('3w') or prose ('3 words') style."""
    if compact:
        return f"{post.word_count}w"
    unit = "word" if post.word_count == 1 else "words"
    return f"{post.word_count} {unit}"


def cluster_size_tier(
    count: int, min_count: int, max_count: int
) -> Literal["sm", "md", "lg"]:
    """Map a cluster's post count into a relative bubble size tier."""
    if max_count <= min_count:
        return "md"
    ratio = (count - min_count) / (max_count - min_count)
    if ratio >= 0.66:
        return "lg"
    if ratio >= 0.33:
        return "md"
    return "sm"


def render_formatted_body_html(body: str) -> str:
    """Render LinkedIn-formatted plain text as safe HTML with clickable links."""
    parts: list[str] = []
    for is_url, segment in split_body_urls(body):
        escaped = html.escape(segment, quote=True)
        if is_url:
            parts.append(
                f'<a href="{escaped}" target="_blank" '
                f'rel="noopener noreferrer" class="li2p-link">{escaped}</a>'
            )
        else:
            parts.append(escaped)
    return "".join(parts)
