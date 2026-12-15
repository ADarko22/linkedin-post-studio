"""NiceGUI Trends configuration card for View and Edit modes."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from nicegui import ui

from linkedin_idea_to_post.app_context import AppContext
from linkedin_idea_to_post.ui.gui import layout, primitives
from linkedin_idea_to_post.ui.gui.config_fields import (
    render_env_badge,
    render_number_field,
)
from linkedin_idea_to_post.ui.gui.config_state import (
    ConfigState,
    group_trend_sources_by_category,
    trend_category_options,
)
from linkedin_idea_to_post.ui.gui.styles import LayoutClass, ThemeColor

# Numeric field specs: (field_key, label, min, max, step); bounds mirror config.py.
_TRENDS_NUM_FIELDS: tuple[tuple[str, str, int, int, int], ...] = (
    ("trends.max_results", "Max Results", 1, 10, 1),
    ("trends.recency_days", "Recency (days)", 1, 365, 1),
)


def render_view_trends(ctx: AppContext, state: ConfigState) -> None:
    with layout.panel_card(size="md"):
        ui.label("Trends").classes(LayoutClass.KV_TITLE)
        for label, field_key, value in (
            ("Max Results", "trends.max_results", ctx.config.trends.max_results),
            ("Recency (days)", "trends.recency_days", ctx.config.trends.recency_days),
        ):
            with ui.row().classes(LayoutClass.KV_ROW):
                with primitives.row(full_width=False, gap="xs", wrap=True):
                    ui.label(label).classes(LayoutClass.KV_KEY)
                    render_env_badge(state, field_key)
                ui.label(str(value)).classes(LayoutClass.KV_VAL)

        with primitives.column(gap="sm"):
            with primitives.row(full_width=False, gap="xs", wrap=True):
                ui.label("Sources").classes(LayoutClass.KV_KEY)
                render_env_badge(state, "trends.sources")

            sources = ctx.config.trends.sources
            if not sources:
                primitives.text("No trend sources configured.", tone="muted")
                return

            for category, group_sources in group_trend_sources_by_category(sources):
                with primitives.column(gap="xs"):
                    ui.label(category).classes(LayoutClass.FILTER_SECTION_LABEL)
                    for source in group_sources:
                        with ui.row().classes(LayoutClass.KV_ROW):
                            with primitives.row(full_width=False, gap="sm", wrap=True):
                                primitives.text(source.name, tone="body")
                                primitives.text(source.target, tone="mono")
                            primitives.pill(
                                "Enabled" if source.enabled else "Disabled",
                                tone="ready" if source.enabled else "neutral",
                            )


def _render_trend_source_row(
    state: ConfigState,
    idx: int,
    source: dict[str, Any],
    *,
    locked: bool,
    on_remove: Callable[[], None],
) -> None:
    with primitives.row(align="start", gap="sm", no_wrap=True):
        cb = primitives.checkbox(
            value=bool(source.get("enabled", True)),
            compact=True,
            disabled=locked,
        )
        cb.tooltip("Enable or disable source")
        cb.on_value_change(
            lambda e, i=idx: state.update_trend_source(i, "enabled", bool(e.value))
        )

        for field_name, label, placeholder in (
            ("name", "Name", "e.g. Euronews"),
            ("target", "Domain", "e.g. euronews.com"),
        ):
            with primitives.column(gap="xs", full_width=False, grow=True):
                inp = primitives.text_input(
                    label,
                    value=str(source.get(field_name) or ""),
                    placeholder=placeholder,
                    clearable=False,
                    disabled=locked,
                )
                inp.on_value_change(
                    lambda e, i=idx, f=field_name: state.update_trend_source(
                        i, f, e.value or ""
                    )
                )
                if err := state.field_errors.get(f"trends.sources.{idx}.{field_name}"):
                    ui.label(err).classes(LayoutClass.FIELD_ERROR)

        category = str(source.get("category") or "").strip()
        with primitives.column(gap="xs", full_width=False, grow=True):
            # Pass list[str] (not dict) so NiceGUI new_value_mode="add-unique" accepts custom areas.
            area_sel = primitives.select_input(
                trend_category_options(category),
                label="Area",
                value=category or None,
                with_input=True,
                new_value_mode="add-unique",
                clearable=True,
                width="full",
                disabled=locked,
            )
            area_sel.on_value_change(
                lambda e, i=idx: state.update_trend_source(i, "category", e.value or "")
            )

        del_btn = primitives.icon_button(
            "delete",
            color=ThemeColor.NEGATIVE,
            tooltip="Remove source",
            shrink=True,
            on_click=on_remove,
        )
        if locked:
            del_btn.disable()


def render_edit_trends(state: ConfigState) -> None:
    sources_locked = state.is_env_locked("trends.sources")
    with layout.panel_card(size="md"):
        ui.label("Trends").classes(LayoutClass.KV_TITLE)
        with ui.element("div").classes(LayoutClass.CONFIG_GRID_2):
            for spec in _TRENDS_NUM_FIELDS:
                render_number_field(state, *spec)

        with primitives.row(justify="between", wrap=True):
            with primitives.row(full_width=False, gap="xs", wrap=True):
                ui.label("Sources").classes(LayoutClass.KV_KEY)
                render_env_badge(state, "trends.sources")
            add_btn = primitives.button(
                "Add source",
                icon="add",
                variant="outline",
                tooltip="Add a web domain source",
            )
            if sources_locked:
                add_btn.disable()

        sources_box = primitives.column(gap="sm")

        def _render_sources() -> None:
            if sources_box.is_deleted:
                return
            sources_box.clear()
            with sources_box:
                if top_err := state.field_errors.get("trends.sources"):
                    ui.label(top_err).classes(LayoutClass.FIELD_ERROR)
                sources = state.trend_sources()
                if not sources:
                    primitives.text("No trend sources configured.", tone="muted")
                    return
                for idx, source in enumerate(sources):
                    _render_trend_source_row(
                        state,
                        idx,
                        source,
                        locked=sources_locked,
                        on_remove=partial(_on_remove, idx),
                    )

        def _on_add() -> None:
            state.add_trend_source()
            _render_sources()

        def _on_remove(index: int) -> None:
            state.remove_trend_source(index)
            _render_sources()

        add_btn.on_click(_on_add)
        _render_sources()
