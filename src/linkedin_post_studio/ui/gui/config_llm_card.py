"""NiceGUI LLM Provider / Model / API Key edit card for Configuration."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import ui

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.config import LLM_PROVIDER_SPECS
from linkedin_post_studio.ui.gui import layout, primitives
from linkedin_post_studio.ui.gui.config_fields import (
    field_block,
    render_number_field,
    render_text_field,
)
from linkedin_post_studio.ui.gui.config_state import (
    LLM_PROVIDERS,
    ConfigState,
    LlmSection,
    llm_models_for_provider,
    llm_settings,
    split_llm_model,
)
from linkedin_post_studio.ui.gui.styles import LayoutClass, ThemeColor

_PROVIDER_SPECS_BY_ID = {spec.id: spec for spec in LLM_PROVIDER_SPECS}
_PROVIDER_KEY_URLS: dict[str, tuple[str, str]] = {
    spec.id: (spec.label, spec.api_key_url)
    for spec in LLM_PROVIDER_SPECS
    if spec.requires_api_key and spec.api_key_url
}
_OLLAMA_SPEC = _PROVIDER_SPECS_BY_ID["ollama"]
_OLLAMA_HINT = (
    "Runs locally via Ollama — no API key needed. "
    "Start Ollama and pull your model first (e.g. ollama pull llama3.2)."
)
_LLM_MODEL_HINT = "Pick a model or type a custom model ID and press Enter."
_PROVIDER_OPTIONS: dict[str, str] = {**LLM_PROVIDERS, "custom": "Custom / Other"}
_LLM_NUM_FIELDS: tuple[tuple[str, str, float, float, float], ...] = (
    ("temperature", "Temperature", 0.0, 2.0, 0.1),
    ("max_tokens", "Max Tokens", 128, 65536, 256),
)


def _api_key_placeholder(
    ctx: AppContext, state: ConfigState, section: LlmSection, provider: str
) -> str:
    if llm_settings(ctx.config, section).has_api_key and not state.provider_changed(
        ctx.config, section
    ):
        return "Leave blank to keep existing key"
    if provider_label := LLM_PROVIDERS.get(provider):
        return f"Enter {provider_label} API key..."
    return "Enter API key..."


def _render_edit_api_key(
    ctx: AppContext,
    state: ConfigState,
    section: LlmSection,
    *,
    on_key_change: Callable[[], None] | None = None,
) -> ui.input:
    # Never pre-fill existing secret material into password inputs; empty input means
    # "keep", while typing a key and toggling "Clear saved API key" stay mutually exclusive.
    with field_block(state, f"{section}.api_key") as locked:
        api_input = primitives.text_input(
            "API Key",
            value=state.api_key_inputs[section],
            clearable=not locked,
            password=True,
            password_toggle_button=True,
            disabled=locked,
        )
        clear_cb = (
            primitives.checkbox(
                "Clear saved API key", value=state.clear_api_keys[section]
            )
            if llm_settings(ctx.config, section).has_api_key and not locked
            else None
        )

        def _on_key_change(ev: Any) -> None:
            state.set_api_key_input(ev.value, section)
            if clear_cb is not None and clear_cb.value != state.clear_api_keys[section]:
                clear_cb.value = state.clear_api_keys[section]
            if on_key_change is not None:
                on_key_change()

        def _on_clear_toggle(ev: Any) -> None:
            state.set_clear_api_key(bool(ev.value), section)
            if api_input.value != state.api_key_inputs[section]:
                api_input.value = state.api_key_inputs[section]
            if on_key_change is not None:
                on_key_change()

        api_input.on_value_change(_on_key_change)
        if clear_cb is not None:
            clear_cb.on_value_change(_on_clear_toggle)
    return api_input


def _render_provider_key_link(row: ui.row, provider: str) -> None:
    row.clear()
    if key_info := _PROVIDER_KEY_URLS.get(provider):
        label, url = key_info
        with row:
            primitives.icon("open_in_new", size="xs", color=ThemeColor.PRIMARY)
            ui.link(f"Get a {label} API key", url, new_tab=True).classes(
                "text-xs text-primary"
            )
        row.set_visibility(True)
    else:
        row.set_visibility(False)


class _LlmSectionEditor:
    """Stateful UI builder for editing one LLM section (provider, model, API key, base URL)."""

    def __init__(
        self, ctx: AppContext, state: ConfigState, section: LlmSection
    ) -> None:
        self._ctx = ctx
        self._state = state
        self._section = section
        self._model_field = f"{section}.model"
        self._last_link_provider: str | None = None
        self._syncing = False

    def render(self) -> None:
        model_str = str(self._state.form_values.get(self._model_field) or "")
        initial_provider, initial_model = split_llm_model(model_str)

        with field_block(self._state, self._model_field) as model_locked:
            with ui.element("div").classes(LayoutClass.CONFIG_GRID_2):
                self._provider_sel = primitives.select_input(
                    _PROVIDER_OPTIONS,
                    label="Provider",
                    value=(
                        initial_provider
                        if initial_provider in _PROVIDER_OPTIONS
                        else "custom"
                    ),
                    width="full",
                    disabled=model_locked,
                )
                # Pass list[str] instead of dict: NiceGUI/Quasar's new_value_mode="add-unique"
                # breaks on dict options when users type custom values absent from the mapping.
                self._model_sel = primitives.select_input(
                    llm_models_for_provider(initial_provider, initial_model or None),
                    label="Model",
                    value=initial_model or None,
                    with_input=True,
                    new_value_mode="add-unique",
                    width="full",
                    disabled=model_locked,
                )
            primitives.text(_LLM_MODEL_HINT, tone="muted")

        self._provider_banner, self._provider_banner_lbl = layout.warning_banner("")

        with primitives.column(gap="xs") as self._api_key_wrap:
            self._api_input = _render_edit_api_key(
                self._ctx,
                self._state,
                self._section,
                on_key_change=self._sync_provider_ui,
            )
            self._api_key_link_row = primitives.row(full_width=False, gap="xs")

        with primitives.column(gap="xs") as self._base_url_wrap:
            self._base_url_input = render_text_field(
                self._state,
                f"{self._section}.base_url",
                "Base URL (optional)",
                placeholder=_OLLAMA_SPEC.default_base_url,
            )
            self._ollama_hint = primitives.text(_OLLAMA_HINT, tone="muted")

        self._sync_provider_ui()
        self._provider_sel.on_value_change(self._on_provider_change)
        self._model_sel.on_value_change(self._on_model_change)

        with ui.element("div").classes(LayoutClass.CONFIG_GRID_2):
            for field_name, label, min_val, max_val, step in _LLM_NUM_FIELDS:
                render_number_field(
                    self._state,
                    f"{self._section}.{field_name}",
                    label,
                    min_val,
                    max_val,
                    step,
                )

    def _sync_provider_ui(self) -> None:
        current_model = str(self._state.form_values.get(self._model_field) or "")
        current_provider, _ = split_llm_model(current_model)
        spec = _PROVIDER_SPECS_BY_ID.get(current_provider)
        requires_key = spec.requires_api_key if spec is not None else True
        provider_label = LLM_PROVIDERS.get(current_provider, "another provider")
        self._provider_banner_lbl.set_text(
            f"You switched to {provider_label}. "
            "Make sure your API key matches this provider."
        )
        self._provider_banner.set_visibility(
            self._state.provider_changed(self._ctx.config, self._section)
        )
        self._api_key_wrap.set_visibility(requires_key)
        self._sync_base_url_ui(current_provider)

        placeholder = _api_key_placeholder(
            self._ctx, self._state, self._section, current_provider
        )
        self._api_input.props(f'placeholder="{placeholder}"')
        if current_provider != self._last_link_provider:
            self._last_link_provider = current_provider
            _render_provider_key_link(self._api_key_link_row, current_provider)

    def _sync_base_url_ui(self, current_provider: str) -> None:
        base_url_field = f"{self._section}.base_url"
        base_url_val = str(self._state.form_values.get(base_url_field) or "")
        if self._base_url_input.value != base_url_val:
            self._base_url_input.value = base_url_val
        base_url_placeholder = (
            _OLLAMA_SPEC.default_base_url
            if current_provider == "ollama"
            else "https://..."
        )
        self._base_url_input.props(f'placeholder="{base_url_placeholder}"')
        self._base_url_wrap.set_visibility(
            current_provider in ("ollama", "custom")
            or bool(base_url_val.strip())
            or self._state.is_env_locked(base_url_field)
        )
        self._ollama_hint.set_visibility(current_provider == "ollama")

    def _on_provider_change(self, ev: Any) -> None:
        if self._syncing:
            return
        new_provider = str(ev.value or "")
        if not new_provider:
            return
        options, selected_model = self._state.select_provider(
            new_provider, self._ctx.config, self._section
        )
        self._syncing = True
        try:
            self._model_sel.set_options(options, value=selected_model)
        finally:
            self._syncing = False
        self._sync_provider_ui()

    def _on_model_change(self, ev: Any) -> None:
        if self._syncing:
            return
        selected_provider = str(self._provider_sel.value or "")
        selected_model = str(ev.value or "").strip()
        resolved_provider, options, resolved_model = self._state.select_model(
            selected_provider, selected_model, self._section
        )
        if (
            resolved_provider != selected_provider
            or (resolved_model or "") != selected_model
        ):
            self._syncing = True
            try:
                if self._provider_sel.value != resolved_provider:
                    self._provider_sel.value = resolved_provider
                self._model_sel.set_options(options, value=resolved_model)
            finally:
                self._syncing = False
        self._sync_provider_ui()


def render_edit_llm_section(
    ctx: AppContext, state: ConfigState, section: LlmSection
) -> None:
    _LlmSectionEditor(ctx, state, section).render()
