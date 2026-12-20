"""NiceGUI Trends configuration card for View and Edit modes."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from nicegui import ui

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.config import freshness_label
from linkedin_post_studio.ui.gui import layout, primitives
from linkedin_post_studio.ui.gui.config_fields import (
    field_block,
    render_env_badge,
    render_number_field,
)
from linkedin_post_studio.ui.gui.config_state import (
    ConfigState,
    group_trend_sources_by_category,
    trend_category_options,
    trend_freshness_options,
)
from linkedin_post_studio.ui.gui.styles import (
    LayoutClass,
    ThemeColor,
    area_color_class,
)

_TRENDS_RECENCY_KEY = "trends.recency_days"
_TRENDS_SOURCES_KEY = "trends.sources"


def render_view_trends(ctx: AppContext, state: ConfigState) -> None:
    with layout.panel_card(size="md"):
        ui.label("Trends").classes(LayoutClass.KV_TITLE)
        for label, field_key, value in (
            ("Max Results", "trends.max_results", str(ctx.config.trends.max_results)),
            (
                "Freshness",
                _TRENDS_RECENCY_KEY,
                freshness_label(ctx.config.trends.recency_days),
            ),
        ):
            with ui.row().classes(LayoutClass.KV_ROW):
                with primitives.row(full_width=False, gap="xs", wrap=True):
                    ui.label(label).classes(LayoutClass.KV_KEY)
                    render_env_badge(state, field_key)
                ui.label(value).classes(LayoutClass.KV_VAL)

        with primitives.column(gap="sm"):
            with primitives.row(full_width=False, gap="xs", wrap=True):
                ui.label("Sources").classes(LayoutClass.KV_KEY)
                render_env_badge(state, _TRENDS_SOURCES_KEY)

            sources = ctx.config.trends.sources
            if not sources:
                primitives.text("No trend sources configured.", tone="muted")
                return

            for category, group_sources in group_trend_sources_by_category(sources):
                with primitives.column(gap="xs"):
                    ui.label(category).classes(
                        f"{LayoutClass.AREA_PILL} {area_color_class(category)}"
                    )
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
    sources_locked = state.is_env_locked(_TRENDS_SOURCES_KEY)
    with layout.panel_card(size="md"):
        ui.label("Trends").classes(LayoutClass.KV_TITLE)
        with ui.element("div").classes(LayoutClass.CONFIG_GRID_2):
            render_number_field(state, "trends.max_results", "Max Results", 1, 10, 1)
            raw_days = state.form_values.get(_TRENDS_RECENCY_KEY, 30)
            current_days = int(raw_days) if isinstance(raw_days, (int, float)) else 30
            with field_block(state, _TRENDS_RECENCY_KEY) as locked:
                freshness_sel = primitives.select_input(
                    trend_freshness_options(current_days),
                    label="Freshness",
                    value=str(current_days),
                    width="full",
                    disabled=locked,
                )
                freshness_sel.on_value_change(
                    lambda e: state.set_field(
                        _TRENDS_RECENCY_KEY,
                        int(e.value) if e.value is not None else 0,
                    )
                )

        with primitives.row(justify="between", wrap=True):
            with primitives.row(full_width=False, gap="xs", wrap=True):
                ui.label("Sources").classes(LayoutClass.KV_KEY)
                render_env_badge(state, _TRENDS_SOURCES_KEY)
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
                if top_err := state.field_errors.get(_TRENDS_SOURCES_KEY):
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
