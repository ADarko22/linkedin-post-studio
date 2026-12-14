"""NiceGUI Configuration tab with single-column View <-> Edit flow.

View mode renders active settings across AI Writer, AI Researcher, Drafting, Trends, and a
collapsed Advanced Settings drawer; Edit mode binds controls to an isolated
``ConfigState`` buffer. Env-overridden fields show lock badges and stay read-only, while
``AppContext`` config-change events keep View mode reactively synchronized across tabs.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

from nicegui import ui

from linkedin_idea_to_post.app_context import AppContext
from linkedin_idea_to_post.config import (
    EMBEDDING_MODEL_PRESETS,
    AppConfig,
    detect_env_overrides,
    resolve_config_path,
    resolve_secrets_path,
)
from linkedin_idea_to_post.ui.gui import layout, primitives
from linkedin_idea_to_post.ui.gui.config_state import (
    DEVICE_OPTIONS,
    LLM_PROVIDERS,
    LLM_SECTIONS,
    ConfigState,
    LlmSection,
    apply_config_save,
    embedding_model_options,
    format_config_value,
    llm_models_for_provider,
    llm_settings,
    split_llm_model,
)
from linkedin_idea_to_post.ui.gui.styles import LayoutClass, Props, ThemeColor

_EMBEDDING_PRESETS = {p.model_name: p for p in EMBEDDING_MODEL_PRESETS}
_ADVANCED_PREFIXES = ("embedding.", "storage.")
_MONO_FIELDS = frozenset(
    {
        "writer_llm.api_key",
        "researcher_llm.api_key",
        "embedding.local_model_path",
        "storage.db_path",
    }
)
_EMBEDDING_CHANGE_WARNING = (
    "Changing the embedding model can change vector dimensions. Existing post "
    "embeddings will need to be regenerated or re-imported for semantic search."
)
_EMBEDDING_CACHE_NOTE = (
    "Local model cache folder updates automatically when you switch models."
)
_CUSTOM_EMBEDDING_DESC = (
    "Custom embedding model ID configured outside built-in presets."
)
_LLM_MODEL_HINT = "Pick a model or type a custom model ID and press Enter."
_PROVIDER_OPTIONS: dict[str, str] = {**LLM_PROVIDERS, "custom": "Custom / Other"}

_PRIMARY_VIEW_SECTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "AI Writer": (
        ("Model", "writer_llm.model"),
        ("API Key", "writer_llm.api_key"),
        ("Temperature", "writer_llm.temperature"),
        ("Max Tokens", "writer_llm.max_tokens"),
    ),
    "AI Researcher": (
        ("Model", "researcher_llm.model"),
        ("API Key", "researcher_llm.api_key"),
        ("Temperature", "researcher_llm.temperature"),
        ("Max Tokens", "researcher_llm.max_tokens"),
    ),
    "Drafting": (
        ("Voice Examples", "drafting.voice_examples_count"),
        ("Knowledge Examples", "drafting.knowledge_examples_count"),
        ("Draft History Limit", "drafting.draft_history_limit"),
    ),
}
_ADVANCED_VIEW_SECTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "Embedding": (
        ("Model", "embedding.model_name"),
        ("Local Cache Path", "embedding.local_model_path"),
        ("Device", "embedding.device"),
    ),
    "Storage": (
        ("Database Path", "storage.db_path"),
        ("Posts Page Size", "storage.post_get_all_page_size"),
    ),
}
_LLM_EDIT_CARDS: tuple[tuple[str, LlmSection], ...] = (
    ("AI Writer", "writer_llm"),
    ("AI Researcher", "researcher_llm"),
)
# Numeric field specs: (field_name_or_key, label, min, max, step); bounds mirror config.py.
_LLM_NUM_FIELDS = (
    ("temperature", "Temperature", 0.0, 2.0, 0.1),
    ("max_tokens", "Max Tokens", 128, 65536, 256),
)
_DRAFTING_NUM_FIELDS = (
    ("drafting.voice_examples_count", "Voice Examples", 0, 10, 1),
    ("drafting.knowledge_examples_count", "Knowledge Examples", 0, 20, 1),
    ("drafting.draft_history_limit", "Draft History Limit", 1, 10, 1),
)
_TRENDS_VIEW_ROWS: tuple[tuple[str, str], ...] = (
    ("Max Results", "trends.max_results"),
    ("Recency (days)", "trends.recency_days"),
)
_TRENDS_NUM_FIELDS = (
    ("trends.max_results", "Max Results", 1, 10, 1),
    ("trends.recency_days", "Recency (days)", 1, 365, 1),
)


def _embedding_description(model_name: str) -> str:
    preset = _EMBEDDING_PRESETS.get(model_name.strip())
    return (
        f"{preset.description} ({preset.size_hint})"
        if preset
        else _CUSTOM_EMBEDDING_DESC
    )


def _display_value(cfg: AppConfig, state: ConfigState, field_key: str) -> str:
    section_name, field_name = field_key.split(".", 1)
    raw = getattr(getattr(cfg, section_name), field_name)
    if section_name in LLM_SECTIONS and field_name == "model":
        provider, model_name = split_llm_model(str(raw))
        if provider in LLM_PROVIDERS and model_name:
            return f"{LLM_PROVIDERS[provider]} — {model_name}"
        return str(raw) or "—"
    if section_name in LLM_SECTIONS and field_name == "api_key":
        return format_config_value("api_key", raw, reveal_secrets=state.reveal_secrets)
    if field_key == "embedding.model_name":
        preset = _EMBEDDING_PRESETS.get(str(raw).strip())
        return f"{preset.label} — {preset.model_name}" if preset else (str(raw) or "—")
    if field_key == "embedding.device":
        return DEVICE_OPTIONS.get(str(raw), str(raw))
    return str(raw)


def _render_env_badge(state: ConfigState, field_key: str) -> None:
    if badge_text := state.env_badge_text(field_key):
        ui.label(badge_text).classes(LayoutClass.ENV_LOCK_BADGE)


def _render_kv_rows(
    cfg: AppConfig, state: ConfigState, rows: tuple[tuple[str, str], ...]
) -> None:
    for label, field_key in rows:
        with ui.row().classes(LayoutClass.KV_ROW):
            with primitives.row(full_width=False, gap="xs", wrap=True):
                ui.label(label).classes(LayoutClass.KV_KEY)
                _render_env_badge(state, field_key)
            val_cls = (
                LayoutClass.KV_VAL_MONO
                if field_key in _MONO_FIELDS
                else LayoutClass.KV_VAL
            )
            ui.label(_display_value(cfg, state, field_key)).classes(val_cls)


@contextmanager
def _field_block(state: ConfigState, field_key: str) -> Iterator[bool]:
    """Wrap an edit control with its env-lock badge above and validation error below."""
    with primitives.column(gap="xs"):
        _render_env_badge(state, field_key)
        yield state.is_env_locked(field_key)
        if error_text := state.field_errors.get(field_key):
            ui.label(error_text).classes(LayoutClass.FIELD_ERROR)


def _render_number_field(
    state: ConfigState,
    field_key: str,
    label: str,
    min_val: float | int,
    max_val: float | int,
    step: float | int,
) -> None:
    raw = state.form_values.get(field_key)
    val = raw if isinstance(raw, (int, float)) else None
    with _field_block(state, field_key) as locked:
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


def _render_text_field(
    state: ConfigState, field_key: str, label: str, *, fallback: str = ""
) -> None:
    val = str(state.form_values.get(field_key, fallback))
    with _field_block(state, field_key) as locked:
        inp = primitives.text_input(label, value=val, clearable=False, disabled=locked)
        inp.on_value_change(lambda e, k=field_key: state.set_field(k, e.value or ""))


def _render_select_field(
    state: ConfigState,
    field_key: str,
    label: str,
    options: list[str] | dict[str, str],
    *,
    fallback: Any = None,
) -> None:
    current = state.form_values.get(field_key, fallback)
    with _field_block(state, field_key) as locked:
        sel = primitives.select_input(
            options,
            label=label,
            value=current if current in options else None,
            width="full",
            disabled=locked,
        )
        sel.on_value_change(lambda e, k=field_key: state.set_field(k, e.value))


def _render_view_trends(ctx: AppContext, state: ConfigState) -> None:
    with layout.panel_card(size="md"):
        ui.label("Trends").classes(LayoutClass.KV_TITLE)
        _render_kv_rows(ctx.config, state, _TRENDS_VIEW_ROWS)

        with primitives.column(gap="xs"):
            with primitives.row(full_width=False, gap="xs", wrap=True):
                ui.label("Sources").classes(LayoutClass.KV_KEY)
                _render_env_badge(state, "trends.sources")

            sources = ctx.config.trends.sources
            if not sources:
                primitives.text("No trend sources configured.", tone="muted")
                return

            for source in sources:
                with ui.row().classes(LayoutClass.KV_ROW):
                    with primitives.row(full_width=False, gap="sm", wrap=True):
                        primitives.text(source.name, tone="body")
                        primitives.text(source.target, tone="mono")
                    primitives.pill(
                        "Enabled" if source.enabled else "Disabled",
                        tone="ready" if source.enabled else "neutral",
                    )


def _render_view_mode(ctx: AppContext, state: ConfigState) -> None:
    for title, rows in _PRIMARY_VIEW_SECTIONS.items():
        with layout.panel_card(size="md"):
            ui.label(title).classes(LayoutClass.KV_TITLE)
            _render_kv_rows(ctx.config, state, rows)

    _render_view_trends(ctx, state)

    with (
        ui.expansion("Advanced Settings", icon="tune", value=False)
        .classes(LayoutClass.CONFIG_EXPANSION)
        .props(Props.DENSE),
        primitives.column(gap="md"),
    ):
        for idx, (title, rows) in enumerate(_ADVANCED_VIEW_SECTIONS.items()):
            if idx:
                primitives.separator()
            with primitives.column(gap="xs"):
                ui.label(title).classes(LayoutClass.KV_TITLE)
                _render_kv_rows(ctx.config, state, rows)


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
    with _field_block(state, f"{section}.api_key") as locked:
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


def _render_edit_llm_section(
    ctx: AppContext, state: ConfigState, section: LlmSection
) -> None:
    model_field = f"{section}.model"
    model_str = str(state.form_values.get(model_field) or "")
    initial_provider, initial_model = split_llm_model(model_str)

    with _field_block(state, model_field) as model_locked:
        with ui.element("div").classes(LayoutClass.CONFIG_GRID_2):
            provider_sel = primitives.select_input(
                _PROVIDER_OPTIONS,
                label="Provider",
                value=initial_provider
                if initial_provider in _PROVIDER_OPTIONS
                else "custom",
                width="full",
                disabled=model_locked,
            )
            # Pass list[str] instead of dict: NiceGUI/Quasar's new_value_mode="add-unique"
            # breaks on dict options when users type custom values absent from the mapping.
            model_sel = primitives.select_input(
                llm_models_for_provider(initial_provider, initial_model or None),
                label="Model",
                value=initial_model or None,
                with_input=True,
                new_value_mode="add-unique",
                width="full",
                disabled=model_locked,
            )
        primitives.text(_LLM_MODEL_HINT, tone="muted")

    provider_banner, provider_banner_lbl = layout.warning_banner("")

    def _sync_provider_ui() -> None:
        current_model = str(state.form_values.get(model_field) or "")
        current_provider, _ = split_llm_model(current_model)
        provider_label = LLM_PROVIDERS.get(current_provider, "another provider")
        provider_banner_lbl.set_text(
            f"You switched to {provider_label}. "
            "Make sure your API key matches this provider."
        )
        provider_banner.set_visibility(state.provider_changed(ctx.config, section))
        placeholder = _api_key_placeholder(ctx, state, section, current_provider)
        api_input.props(f'placeholder="{placeholder}"')

    api_input = _render_edit_api_key(
        ctx, state, section, on_key_change=_sync_provider_ui
    )
    _sync_provider_ui()

    syncing = False

    def _on_provider_change(ev: Any) -> None:
        nonlocal syncing
        if syncing:
            return
        new_provider = str(ev.value or "")
        if not new_provider:
            return
        options, selected_model = state.select_provider(
            new_provider, ctx.config, section
        )
        syncing = True
        try:
            model_sel.set_options(options, value=selected_model)
        finally:
            syncing = False
        _sync_provider_ui()

    def _on_model_change(ev: Any) -> None:
        nonlocal syncing
        if syncing:
            return
        selected_provider = str(provider_sel.value or "")
        selected_model = str(ev.value or "").strip()
        resolved_provider, options, resolved_model = state.select_model(
            selected_provider, selected_model, section
        )
        if (
            resolved_provider != selected_provider
            or (resolved_model or "") != selected_model
        ):
            syncing = True
            try:
                if provider_sel.value != resolved_provider:
                    provider_sel.value = resolved_provider
                model_sel.set_options(options, value=resolved_model)
            finally:
                syncing = False
        _sync_provider_ui()

    provider_sel.on_value_change(_on_provider_change)
    model_sel.on_value_change(_on_model_change)

    with ui.element("div").classes(LayoutClass.CONFIG_GRID_2):
        for field_name, label, min_val, max_val, step in _LLM_NUM_FIELDS:
            _render_number_field(
                state, f"{section}.{field_name}", label, min_val, max_val, step
            )


def _render_edit_embedding(ctx: AppContext, state: ConfigState) -> None:
    with primitives.column(gap="sm"):
        ui.label("Embedding").classes(LayoutClass.KV_TITLE)
        emb_key = "embedding.model_name"
        emb_str = str(
            state.form_values.get(emb_key, ctx.config.embedding.model_name) or ""
        )
        emb_opts = embedding_model_options(emb_str or None)
        with _field_block(state, emb_key) as emb_locked:
            emb_sel = primitives.select_input(
                emb_opts,
                label="Embedding Model",
                value=emb_str if emb_str in emb_opts else None,
                width="full",
                disabled=emb_locked,
            )
            desc_label = primitives.text(_embedding_description(emb_str), tone="muted")
            primitives.text(_EMBEDDING_CACHE_NOTE, tone="muted")

        warn_banner, _ = layout.warning_banner(_EMBEDDING_CHANGE_WARNING)
        warn_banner.set_visibility(state.embedding_model_changed(ctx.config))

        def _on_emb_change(ev: Any) -> None:
            selected = str(ev.value) if ev.value is not None else ""
            state.set_field(emb_key, ev.value)
            desc_label.set_text(_embedding_description(selected))
            warn_banner.set_visibility(state.embedding_model_changed(ctx.config))

        emb_sel.on_value_change(_on_emb_change)
        _render_select_field(
            state,
            "embedding.device",
            "Device",
            DEVICE_OPTIONS,
            fallback=ctx.config.embedding.device,
        )


def _render_edit_storage(ctx: AppContext, state: ConfigState) -> None:
    with primitives.column(gap="sm"):
        ui.label("Storage").classes(LayoutClass.KV_TITLE)
        _render_text_field(
            state,
            "storage.db_path",
            "Database Path",
            fallback=str(ctx.config.storage.db_path),
        )
        _render_number_field(
            state, "storage.post_get_all_page_size", "Posts Page Size", 1, 200, 1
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
            ("name", "Name", "e.g. Martin Fowler"),
            ("target", "Domain", "e.g. martinfowler.com"),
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

        del_btn = primitives.icon_button(
            "delete",
            color=ThemeColor.NEGATIVE,
            tooltip="Remove source",
            shrink=True,
            on_click=on_remove,
        )
        if locked:
            del_btn.disable()


def _render_edit_trends(state: ConfigState) -> None:
    sources_locked = state.is_env_locked("trends.sources")
    with layout.panel_card(size="md"):
        ui.label("Trends").classes(LayoutClass.KV_TITLE)
        with ui.element("div").classes(LayoutClass.CONFIG_GRID_2):
            for spec in _TRENDS_NUM_FIELDS:
                _render_number_field(state, *spec)

        with primitives.row(justify="between", wrap=True):
            with primitives.row(full_width=False, gap="xs", wrap=True):
                ui.label("Sources").classes(LayoutClass.KV_KEY)
                _render_env_badge(state, "trends.sources")
            add_btn = primitives.button(
                "Add source",
                icon="add",
                variant="outline",
                tooltip="Add a web domain source",
            )
            if sources_locked:
                add_btn.disable()

        if sources_err := state.field_errors.get("trends.sources"):
            ui.label(sources_err).classes(LayoutClass.FIELD_ERROR)

        sources_box = primitives.column(gap="sm")

        def _render_sources() -> None:
            if sources_box.is_deleted:
                return
            sources_box.clear()
            with sources_box:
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


def _render_edit_mode(ctx: AppContext, state: ConfigState) -> None:
    if general_error := state.field_errors.get("__all__"):
        layout.warning_banner(
            general_error, icon="error_outline", icon_color=ThemeColor.NEGATIVE
        )

    for title, section in _LLM_EDIT_CARDS:
        with layout.panel_card(size="md"):
            ui.label(title).classes(LayoutClass.KV_TITLE)
            _render_edit_llm_section(ctx, state, section)

    with layout.panel_card(size="md"):
        ui.label("Drafting").classes(LayoutClass.KV_TITLE)
        with ui.element("div").classes(LayoutClass.CONFIG_GRID_3):
            for spec in _DRAFTING_NUM_FIELDS:
                _render_number_field(state, *spec)

    _render_edit_trends(state)

    should_open = any(
        k.startswith(_ADVANCED_PREFIXES) for k in state.field_errors
    ) or state.embedding_model_changed(ctx.config)
    with (
        ui.expansion("Advanced Settings", icon="tune", value=should_open)
        .classes(LayoutClass.CONFIG_EXPANSION)
        .props(Props.DENSE),
        primitives.column(gap="md"),
    ):
        _render_edit_embedding(ctx, state)
        primitives.separator()
        _render_edit_storage(ctx, state)


def _render_header(
    ctx: AppContext,
    state: ConfigState,
    *,
    on_toggle_secrets: Callable[[], None],
    on_edit: Callable[[], None],
    on_cancel: Callable[[], None],
    on_save: Callable[[], None],
) -> None:
    status_text, status_tone = state.status_pill(ctx.config)
    with primitives.row(justify="between", wrap=True):
        with primitives.column(gap="xs", full_width=False):
            with primitives.row(full_width=False, gap="sm", wrap=True):
                primitives.heading("Configuration", level=1)
                primitives.pill(status_text, tone=status_tone)
            with primitives.row(full_width=False, gap="xs", wrap=True):
                primitives.text(str(state.resolved_path), tone="mono", break_all=True)
                _render_env_badge(state, "config_path")

        with primitives.row(full_width=False, gap="xs", shrink=True):
            if state.mode == "view":
                primitives.button(
                    "Hide Secrets" if state.reveal_secrets else "Show Secrets",
                    icon="visibility_off" if state.reveal_secrets else "visibility",
                    variant="flat",
                    hover_label=True,
                    tooltip="Toggle secrets visibility",
                    on_click=on_toggle_secrets,
                )
                primitives.button(
                    "Edit",
                    icon="edit",
                    variant="primary",
                    tooltip="Edit configuration",
                    on_click=on_edit,
                )
            else:
                primitives.button(
                    "Cancel",
                    icon="close",
                    variant="outline",
                    tooltip="Discard changes",
                    on_click=on_cancel,
                )
                primitives.button(
                    "Save",
                    icon="check",
                    variant="primary",
                    tooltip="Save & Apply",
                    on_click=on_save,
                )


def build_config_tab(
    ctx: AppContext, toml_path: Path | None = None
) -> Callable[[], None]:
    state = ConfigState(
        resolved_path=resolve_config_path(toml_path),
        secrets_path=resolve_secrets_path(),
        env_overrides=detect_env_overrides(),
    )

    with ui.column().classes(LayoutClass.CONFIG_CONTAINER):
        header_card = layout.panel_card(size="sm")
        body_box = primitives.column(scroll=True)

    def render() -> None:
        if header_card.is_deleted or body_box.is_deleted:
            return
        header_card.clear()
        with header_card:
            _render_header(
                ctx,
                state,
                on_toggle_secrets=on_toggle_secrets,
                on_edit=open_edit_mode,
                on_cancel=on_cancel,
                on_save=on_save,
            )

        body_box.clear()
        with body_box:
            if state.mode == "edit":
                _render_edit_mode(ctx, state)
            else:
                _render_view_mode(ctx, state)

    def on_toggle_secrets() -> None:
        state.toggle_secrets()
        render()

    def open_edit_mode() -> None:
        if state.mode == "edit":
            return
        state.sync_env_overrides(detect_env_overrides())
        state.enter_edit(ctx.config)
        render()

    def on_cancel() -> None:
        state.cancel_edit()
        render()

    def on_save() -> None:
        result = apply_config_save(ctx, state)
        # Notify before render(): header_card.clear() deletes the Save button's
        # parent row, which invalidates ui.context.slot for subsequent ui.notify().
        ui.notify(result.message, type=result.tone)
        render()

    def on_config_changed(_cfg: AppConfig, _changed: frozenset[str]) -> None:
        state.sync_env_overrides(detect_env_overrides())
        # Never re-render while editing so external reloads cannot wipe unsaved inputs.
        if state.mode == "view":
            render()

    unsubscribe = ctx.subscribe_config_changed(on_config_changed)
    layout.on_client_delete(unsubscribe)

    render()
    return open_edit_mode
