from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, Literal

from nicegui import ui

from linkedin_idea_to_post.domain.insights import TopicCluster
from linkedin_idea_to_post.domain.post import Post, PostStatus
from linkedin_idea_to_post.ui.gui import layout, primitives
from linkedin_idea_to_post.ui.gui.formatting import (
    format_hashtags,
    format_post_pill_label,
    format_short_date,
    format_word_count,
    post_short_preview,
)
from linkedin_idea_to_post.ui.gui.styles import LayoutClass


def _bind_selection_checkbox(
    selected: bool,
    on_toggle: Callable[[bool, ui.checkbox], Any] | None,
) -> ui.checkbox:
    cb = primitives.checkbox(value=selected, compact=True)
    if on_toggle is not None:
        cb.on_value_change(lambda e, box=cb: on_toggle(bool(e.value), box))
    return cb


def _post_meta_row(
    post: Post,
    *,
    badge_text: str | None = None,
    extra: Callable[[], Any] | None = None,
) -> None:
    with primitives.row(full_width=False, shrink=True, gap="xs", no_wrap=True):
        primitives.text(format_word_count(post), tone="mono", shrink=True)
        if badge_text:
            primitives.pill(badge_text)
        if extra is not None:
            extra()


def post_pill(post: Post) -> ui.label:
    tone: primitives.PillTone = (
        "published" if post.status == PostStatus.PUBLISHED else "draft"
    )
    return primitives.pill(format_post_pill_label(post.origin, post.status), tone=tone)


def post_summary_card(post: Post, on_select: Callable[[Post], Any]) -> ui.card:
    card = layout.panel_card(size="interactive").on(
        "click", lambda _, p=post: on_select(p)
    )
    with card, primitives.row(justify="between", no_wrap=True, gap="md"):
        primitives.text(post_short_preview(post), tone="preview", grow=True)
        with primitives.row(full_width=False, shrink=True, gap="sm", no_wrap=True):
            with primitives.post_cell("words"):
                primitives.pill(format_word_count(post), tone="words")
            with primitives.post_cell("date"):
                primitives.text(format_short_date(post), tone="date", shrink=True)
            with primitives.post_cell("status"):
                post_pill(post)
    return card


def set_card_muted(card: ui.card, muted: bool) -> None:
    """Toggle standby muted styling on a context card in-place."""
    if muted:
        card.classes(add=LayoutClass.CARD_UNCHECKED)
    else:
        card.classes(remove=LayoutClass.CARD_UNCHECKED)


def context_post_card(
    post: Post,
    *,
    selected: bool = False,
    on_toggle: Callable[[bool, ui.checkbox], Any] | None = None,
    on_preview: Callable[[Post], Any],
    badge_text: str | None = None,
    accent: Literal["manual", "suggested"] | None = None,
    trailing_controls: Callable[[], Any] | None = None,
    footer_controls: Callable[[], Any] | None = None,
) -> tuple[ui.card, ui.checkbox]:
    card = layout.panel_card(size="compact", accent=accent)
    set_card_muted(card, not selected)

    def _on_checkbox_change(checked: bool, box: ui.checkbox) -> None:
        if on_toggle is not None:
            on_toggle(checked, box)
        # Read post-callback box.value so limit rejections that revert the checkbox
        # keep card opacity synchronized with actual selection state.
        if not card.is_deleted:
            set_card_muted(card, not bool(box.value))

    with card:
        with primitives.row(justify="between", no_wrap=True, gap="sm"):
            cb = _bind_selection_checkbox(selected, _on_checkbox_change)
            preview = primitives.text(
                post_short_preview(post),
                tone="preview",
                grow=True,
                clickable=True,
            )
            preview.on("click", lambda _, p=post: on_preview(p))
            _post_meta_row(post, badge_text=badge_text, extra=trailing_controls)
        if footer_controls is not None:
            with ui.element("div").classes(LayoutClass.CARD_FOOTER_INDENT):
                footer_controls()
    return card, cb


def expandable_post_card(
    post: Post,
    *,
    selected: bool = False,
    on_toggle: Callable[[bool, ui.checkbox], Any] | None = None,
    badge_text: str | None = None,
) -> tuple[ui.card, ui.checkbox]:
    card = layout.panel_card(size="compact")
    with card, primitives.row(align="start", no_wrap=True):
        cb = _bind_selection_checkbox(selected, on_toggle)
        exp = primitives.expansion(grow=True)
        with exp.add_slot("header"), primitives.row(justify="between"):
            preview = primitives.text(
                post_short_preview(post), tone="preview_wrap", grow=True
            )
            preview.bind_visibility_from(
                exp, "value", backward=lambda expanded: not expanded
            )
            _post_meta_row(post, badge_text=badge_text)

        with exp, primitives.column(gap="xs"):
            primitives.separator()
            tags = format_hashtags(post)
            if tags:
                primitives.text(tags, tone="tags")
            primitives.formatted_text(post.body, tone="prose")

    return card, cb


def search_result_card(
    post: Post,
    *,
    on_preview: Callable[[Post], Any],
    on_add_voice: Callable[[Post], Any],
    on_add_knowledge: Callable[[Post], Any],
) -> ui.card:
    def _actions() -> None:
        primitives.button(
            "Voice",
            icon="add",
            variant="outline",
            size="xs",
            on_click=lambda _, p=post: on_add_voice(p),
        )
        primitives.button(
            "Knowledge",
            icon="add",
            variant="outline",
            size="xs",
            on_click=lambda _, p=post: on_add_knowledge(p),
        )

    card = layout.panel_card(size="compact")
    with card, primitives.row(justify="between", wrap=True):
        preview = primitives.text(
            post_short_preview(post),
            tone="preview_wrap",
            grow=True,
            clickable=True,
        )
        preview.on("click", lambda _, p=post: on_preview(p))
        _post_meta_row(post, extra=_actions)
    return card


def topic_cluster_card(
    cluster: TopicCluster,
    *,
    size_tier: Literal["sm", "md", "lg"] = "md",
    on_click: Callable[[TopicCluster], Any],
) -> ui.element:
    tooltip = f"{cluster.label} · {cluster.count} post(s)"
    card = primitives.cluster_card(tooltip=tooltip)
    with card:
        primitives.cluster_circle(cluster.count, size_tier=size_tier)
        primitives.cluster_label(cluster.label)
    card.on("click", lambda _, c=cluster: on_click(c))
    return card


def render_post_list(
    container: ui.column,
    posts: Sequence[Post],
    on_select: Callable[[Post], Any],
    *,
    empty_message: str = "No posts found.",
) -> None:
    container.clear()
    with container:
        if not posts:
            primitives.text(empty_message, tone="empty")
            return
        for post in posts:
            post_summary_card(post, on_select)
