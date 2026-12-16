from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from linkedin_idea_to_post.domain.post import Post, PostOrigin, PostStatus
from linkedin_idea_to_post.ui.gui.formatting import (
    ORIGIN_LABELS,
    ORIGIN_SHORT_LABELS,
    STATUS_LABELS,
    STATUS_SHORT_LABELS,
    cluster_size_tier,
    format_created_at,
    format_hashtags,
    format_post_badge,
    format_post_pill_label,
    format_short_date,
    format_trend_date,
    format_word_count,
    post_short_preview,
    render_formatted_body_html,
    status_badge_color,
)


def _make_post(
    *,
    body: str = "Hello LinkedIn world",
    hashtags: set[str] | None = None,
    origin: PostOrigin = PostOrigin.HUMAN,
    status: PostStatus = PostStatus.PUBLISHED,
) -> Post:
    return Post(
        id=UUID(int=1),
        url=None,
        body=body,
        hashtags=hashtags if hashtags is not None else set(),
        origin=origin,
        status=status,
        created_at=datetime(2026, 3, 15, 14, 30, tzinfo=UTC),
        updated_at=datetime(2026, 3, 15, 14, 30, tzinfo=UTC),
    )


def test_formatting_module_does_not_import_nicegui() -> None:
    formatting_path = (
        Path(__file__).resolve().parents[4]
        / "src"
        / "linkedin_idea_to_post"
        / "ui"
        / "gui"
        / "formatting.py"
    )
    tree = ast.parse(formatting_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(alias.name.startswith("nicegui") for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith("nicegui")


def test_format_created_at_and_short_date_render_utc_timestamps() -> None:
    post = _make_post()
    assert format_created_at(post) == "2026-03-15 14:30 UTC"
    assert format_short_date(post) == "2026-03-15"


def test_format_trend_date_normalizes_iso_timestamps_and_preserves_relative_labels() -> (
    None
):
    assert format_trend_date("2026-12-01T10:12:09+00:00") == "2026-12-01"
    assert format_trend_date("2026-12-09T15:38:12Z") == "2026-12-09"
    assert format_trend_date("2026-12-14") == "2026-12-14"
    assert format_trend_date("  5 days ago  ") == "5 days ago"
    assert format_trend_date(None) == ""
    assert format_trend_date("   ") == ""


def test_status_badge_color_and_labels() -> None:
    assert status_badge_color(PostStatus.PUBLISHED) == "positive"
    assert status_badge_color(PostStatus.DRAFT) == "warning"
    assert (
        format_post_badge(PostOrigin.AI_DRAFT, PostStatus.DRAFT) == "AI_DRAFT · DRAFT"
    )
    assert (
        format_post_pill_label(PostOrigin.HUMAN, PostStatus.PUBLISHED) == "HUMAN · PUB"
    )
    assert format_post_pill_label(PostOrigin.AI_DRAFT, PostStatus.DRAFT) == "AI · DRAFT"
    assert format_post_pill_label(PostOrigin.AI_EDIT, PostStatus.DRAFT) == "AI · DRAFT"
    assert set(ORIGIN_LABELS.keys()) == set(PostOrigin)
    assert set(STATUS_LABELS.keys()) == set(PostStatus)
    assert set(ORIGIN_SHORT_LABELS.keys()) == set(PostOrigin)
    assert set(STATUS_SHORT_LABELS.keys()) == set(PostStatus)

    with pytest.raises(TypeError):
        ORIGIN_LABELS[PostOrigin.HUMAN] = "Other"  # type: ignore[index]


def test_post_short_preview_collapses_whitespace_and_truncates() -> None:
    short = _make_post(body="Line one\n\n   Line two")
    assert post_short_preview(short) == "Line one Line two"
    assert post_short_preview(short, max_chars=0) == ""

    long_post = _make_post(body="word " * 30)
    preview = post_short_preview(long_post, max_chars=20)
    assert len(preview) <= 20
    assert preview.endswith("…")


def test_format_hashtags_sorts_and_prefixes() -> None:
    post = _make_post(hashtags={"python", "#ai"})
    assert format_hashtags(post) == "#ai #python"
    assert format_hashtags(_make_post(hashtags=set())) == ""


def test_format_word_count() -> None:
    single = _make_post(body="One")
    assert format_word_count(single) == "1w"
    assert format_word_count(single, compact=False) == "1 word"

    multi = _make_post(body="Hello LinkedIn world")
    assert format_word_count(multi) == "3w"
    assert format_word_count(multi, compact=False) == "3 words"


def test_render_formatted_body_html_escapes_html_and_links_urls() -> None:
    body = "🚀 𝗛𝗼𝗼𝗸 <script>alert(1)</script>\nSee https://example.com/a?x=1&y=2."
    rendered = render_formatted_body_html(body)
    assert "<script>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert (
        '<a href="https://example.com/a?x=1&amp;y=2" target="_blank" '
        'rel="noopener noreferrer" class="li2p-link">'
        "https://example.com/a?x=1&amp;y=2</a>."
    ) in rendered


def test_cluster_size_tier() -> None:
    assert cluster_size_tier(5, 5, 5) == "md"
    assert cluster_size_tier(1, 1, 10) == "sm"
    assert cluster_size_tier(5, 1, 10) == "md"
    assert cluster_size_tier(10, 1, 10) == "lg"
