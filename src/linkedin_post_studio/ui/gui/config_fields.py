"""Shared NiceGUI field helpers for Configuration View and Edit cards."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from nicegui import ui

from linkedin_post_studio.ui.gui import primitives
from linkedin_post_studio.ui.gui.config_state import ConfigState
from linkedin_post_studio.ui.gui.styles import LayoutClass


def render_env_badge(state: ConfigState, field_key: str) -> None:
    if badge_text := state.env_badge_text(field_key):
        ui.label(badge_text).classes(LayoutClass.ENV_LOCK_BADGE)


def render_kv_row(
    state: ConfigState,
    label: str,
    field_key: str,
    value: str,
    *,
    mono: bool = False,
) -> None:
    with ui.row().classes(LayoutClass.KV_ROW):
        with primitives.row(full_width=False, gap="xs", wrap=True):
            ui.label(label).classes(LayoutClass.KV_KEY)
            render_env_badge(state, field_key)
        ui.label(value).classes(LayoutClass.KV_VAL_MONO if mono else LayoutClass.KV_VAL)


@contextmanager
def field_block(state: ConfigState, field_key: str) -> Iterator[bool]:
    """Wrap an edit control with its env-lock badge above and validation error below."""
    with primitives.column(gap="xs"):
        render_env_badge(state, field_key)
        yield state.is_env_locked(field_key)
        if error_text := state.field_errors.get(field_key):
            ui.label(error_text).classes(LayoutClass.FIELD_ERROR)


def render_number_field(
    state: ConfigState,
    field_key: str,
    label: str,
    min_val: float | int,
    max_val: float | int,
    step: float | int,
) -> None:
    raw = state.form_values.get(field_key)
    val = raw if isinstance(raw, (int, float)) else None
    with field_block(state, field_key) as locked:
        inp = primitives.number_input(
            label,
            value=val,
            min_val=min_val,
            max_val=max_val,
            step=step,
            width="full",
            disabled=locked,
        )
        inp.on_value_change(lambda e, k=field_key: state.set_field(k, e.value))


def render_text_field(
    state: ConfigState,
    field_key: str,
    label: str,
    *,
    fallback: str = "",
    placeholder: str = "",
) -> ui.input:
    val = str(state.form_values.get(field_key, fallback))
    with field_block(state, field_key) as locked:
        inp = primitives.text_input(
            label,
            value=val,
            placeholder=placeholder,
            clearable=False,
            disabled=locked,
        )
        inp.on_value_change(lambda e, k=field_key: state.set_field(k, e.value or ""))
    return inp


def render_select_field(
    state: ConfigState,
    field_key: str,
    label: str,
    options: list[str] | dict[str, str],
    *,
    fallback: Any = None,
) -> None:
    current = state.form_values.get(field_key, fallback)
    with field_block(state, field_key) as locked:
        sel = primitives.select_input(
            options,
            label=label,
            value=current if current in options else None,
            width="full",
            disabled=locked,
        )
        sel.on_value_change(lambda e, k=field_key: state.set_field(k, e.value))
