"""NiceGUI Configuration tab with single-column View <-> Edit flow.

View mode renders active settings across AI Writer, AI Researcher, Drafting, Trends, and a
collapsed Advanced Settings drawer; Edit mode binds controls to an isolated
``ConfigState`` buffer. Env-overridden fields show lock badges and stay read-only, while
``AppContext`` config-change events keep View mode reactively synchronized across tabs.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from importlib.metadata import version
from pathlib import Path
from typing import Any

from nicegui import ui

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.config import (
    APP_NAME,
    EMBEDDING_MODEL_PRESETS,
    LLM_PROVIDER_SPECS,
    AppConfig,
    detect_env_overrides,
    resolve_config_path,
    resolve_secrets_path,
)
from linkedin_post_studio.ui.gui import layout, primitives
from linkedin_post_studio.ui.gui.config_fields import (
    field_block,
    render_env_badge,
    render_number_field,
    render_select_field,
    render_text_field,
)
from linkedin_post_studio.ui.gui.config_state import (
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
from linkedin_post_studio.ui.gui.config_trends_card import (
    render_edit_trends,
    render_view_trends,
)
from linkedin_post_studio.ui.gui.helpers import TaskTracker
from linkedin_post_studio.ui.gui.styles import LayoutClass, Props, ThemeColor

_EMBEDDING_PRESETS = {p.model_name: p for p in EMBEDDING_MODEL_PRESETS}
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
_API_KEY_LABEL = "API Key"
_MAX_TOKENS_LABEL = "Max Tokens"
_EMBEDDING_MODEL_KEY = "embedding.model_name"
_EMBEDDING_DEVICE_KEY = "embedding.device"
_STORAGE_DB_PATH_KEY = "storage.db_path"
_LOGGING_FILE_PATH_KEY = "logging.file_path"

_ADVANCED_PREFIXES = ("embedding.", "storage.", "logging.")
_MONO_FIELDS = frozenset(
    {
        "writer_llm.api_key",
        "writer_llm.base_url",
        "researcher_llm.api_key",
        "researcher_llm.base_url",
        "embedding.local_model_path",
        _STORAGE_DB_PATH_KEY,
        _LOGGING_FILE_PATH_KEY,
    }
)
_EMBEDDING_CHANGE_WARNING = (
    "Changing the embedding model will automatically re-embed your archive in the "
    "background so semantic search and insights stay consistent."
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
        (_API_KEY_LABEL, "writer_llm.api_key"),
        ("Temperature", "writer_llm.temperature"),
        (_MAX_TOKENS_LABEL, "writer_llm.max_tokens"),
    ),
    "AI Researcher": (
        ("Model", "researcher_llm.model"),
        (_API_KEY_LABEL, "researcher_llm.api_key"),
        ("Temperature", "researcher_llm.temperature"),
        (_MAX_TOKENS_LABEL, "researcher_llm.max_tokens"),
    ),
    "Drafting": (
        ("Voice Examples", "drafting.voice_examples_count"),
        ("Knowledge Examples", "drafting.knowledge_examples_count"),
        ("Draft History Limit", "drafting.draft_history_limit"),
    ),
}
_ADVANCED_VIEW_SECTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "Embedding": (
        ("Model", _EMBEDDING_MODEL_KEY),
        ("Local Cache Path", "embedding.local_model_path"),
        ("Device", _EMBEDDING_DEVICE_KEY),
    ),
    "Storage": (
        ("Database Path", _STORAGE_DB_PATH_KEY),
        ("Posts Page Size", "storage.post_get_all_page_size"),
    ),
    "Logging": (
        ("Log File Path", _LOGGING_FILE_PATH_KEY),
        ("Max Log Size (MB)", "logging.max_size_mb"),
        ("Backup Files", "logging.backup_count"),
    ),
}
_LLM_EDIT_CARDS: tuple[tuple[str, LlmSection], ...] = (
    ("AI Writer", "writer_llm"),
    ("AI Researcher", "researcher_llm"),
)
# Numeric field specs: (field_name_or_key, label, min, max, step); bounds mirror config.py.
_LLM_NUM_FIELDS = (
    ("temperature", "Temperature", 0.0, 2.0, 0.1),
    ("max_tokens", _MAX_TOKENS_LABEL, 128, 65536, 256),
)
_DRAFTING_NUM_FIELDS = (
    ("drafting.voice_examples_count", "Voice Examples", 0, 10, 1),
    ("drafting.knowledge_examples_count", "Knowledge Examples", 0, 20, 1),
    ("drafting.draft_history_limit", "Draft History Limit", 1, 10, 1),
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
        section_cfg = getattr(cfg, section_name)
        if not section_cfg.requires_api_key:
            return "Not required (local)"
        return format_config_value("api_key", raw, reveal_secrets=state.reveal_secrets)
    if section_name in LLM_SECTIONS and field_name == "base_url":
        return getattr(cfg, section_name).resolved_base_url or "—"
    if field_key == _EMBEDDING_MODEL_KEY:
        preset = _EMBEDDING_PRESETS.get(str(raw).strip())
        return f"{preset.label} — {preset.model_name}" if preset else (str(raw) or "—")
    if field_key == _EMBEDDING_DEVICE_KEY:
        return DEVICE_OPTIONS.get(str(raw), str(raw))
    return str(raw)


def _render_kv_rows(
    cfg: AppConfig, state: ConfigState, rows: tuple[tuple[str, str], ...]
) -> None:
    for label, field_key in rows:
        with ui.row().classes(LayoutClass.KV_ROW):
            with primitives.row(full_width=False, gap="xs", wrap=True):
                ui.label(label).classes(LayoutClass.KV_KEY)
                render_env_badge(state, field_key)
            val_cls = (
                LayoutClass.KV_VAL_MONO
                if field_key in _MONO_FIELDS
                else LayoutClass.KV_VAL
            )
            ui.label(_display_value(cfg, state, field_key)).classes(val_cls)


def _render_view_mode(ctx: AppContext, state: ConfigState) -> None:
    for title, rows in _PRIMARY_VIEW_SECTIONS.items():
        with layout.panel_card(size="md"):
            ui.label(title).classes(LayoutClass.KV_TITLE)
            display_rows = list(rows)
            section_name = rows[0][1].split(".", 1)[0]
            if (
                section_name in LLM_SECTIONS
                and getattr(ctx.config, section_name).resolved_base_url
            ):
                display_rows.insert(2, ("Base URL", f"{section_name}.base_url"))
            _render_kv_rows(ctx.config, state, tuple(display_rows))

    render_view_trends(ctx, state)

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
    with field_block(state, f"{section}.api_key") as locked:
        api_input = primitives.text_input(
            _API_KEY_LABEL,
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

    with field_block(state, model_field) as model_locked:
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
    last_link_provider: str | None = None

    def _sync_provider_ui() -> None:
        nonlocal last_link_provider
        current_model = str(state.form_values.get(model_field) or "")
        current_provider, _ = split_llm_model(current_model)
        spec = _PROVIDER_SPECS_BY_ID.get(current_provider)
        requires_key = spec.requires_api_key if spec is not None else True
        provider_label = LLM_PROVIDERS.get(current_provider, "another provider")
        provider_banner_lbl.set_text(
            f"You switched to {provider_label}. "
            "Make sure your API key matches this provider."
        )
        provider_banner.set_visibility(state.provider_changed(ctx.config, section))
        api_key_wrap.set_visibility(requires_key)
        base_url_field = f"{section}.base_url"
        base_url_val = str(state.form_values.get(base_url_field) or "")
        if base_url_input.value != base_url_val:
            base_url_input.value = base_url_val
        base_url_placeholder = (
            _OLLAMA_SPEC.default_base_url
            if current_provider == "ollama"
            else "https://..."
        )
        base_url_input.props(f'placeholder="{base_url_placeholder}"')
        base_url_wrap.set_visibility(
            current_provider in ("ollama", "custom")
            or bool(base_url_val.strip())
            or state.is_env_locked(base_url_field)
        )
        ollama_hint.set_visibility(current_provider == "ollama")
        placeholder = _api_key_placeholder(ctx, state, section, current_provider)
        api_input.props(f'placeholder="{placeholder}"')
        if current_provider != last_link_provider:
            last_link_provider = current_provider
            api_key_link_row.clear()
            if key_info := _PROVIDER_KEY_URLS.get(current_provider):
                label, url = key_info
                with api_key_link_row:
                    primitives.icon("open_in_new", size="xs", color=ThemeColor.PRIMARY)
                    ui.link(f"Get a {label} API key", url, new_tab=True).classes(
                        "text-xs text-primary"
                    )
                api_key_link_row.set_visibility(True)
            else:
                api_key_link_row.set_visibility(False)

    with primitives.column(gap="xs") as api_key_wrap:
        api_input = _render_edit_api_key(
            ctx, state, section, on_key_change=_sync_provider_ui
        )
        api_key_link_row = primitives.row(full_width=False, gap="xs")

    with primitives.column(gap="xs") as base_url_wrap:
        base_url_input = render_text_field(
            state,
            f"{section}.base_url",
            "Base URL (optional)",
            placeholder=_OLLAMA_SPEC.default_base_url,
        )
        ollama_hint = primitives.text(_OLLAMA_HINT, tone="muted")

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
            render_number_field(
                state, f"{section}.{field_name}", label, min_val, max_val, step
            )


def _render_edit_embedding(ctx: AppContext, state: ConfigState) -> None:
    with primitives.column(gap="sm"):
        ui.label("Embedding").classes(LayoutClass.KV_TITLE)
        emb_key = _EMBEDDING_MODEL_KEY
        emb_str = str(
            state.form_values.get(emb_key, ctx.config.embedding.model_name) or ""
        )
        emb_opts = embedding_model_options(emb_str or None)
        with field_block(state, emb_key) as emb_locked:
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
        render_select_field(
            state,
            _EMBEDDING_DEVICE_KEY,
            "Device",
            DEVICE_OPTIONS,
            fallback=ctx.config.embedding.device,
        )


def _render_edit_storage(ctx: AppContext, state: ConfigState) -> None:
    with primitives.column(gap="sm"):
        ui.label("Storage").classes(LayoutClass.KV_TITLE)
        render_text_field(
            state,
            _STORAGE_DB_PATH_KEY,
            "Database Path",
            fallback=str(ctx.config.storage.db_path),
        )
        render_number_field(
            state, "storage.post_get_all_page_size", "Posts Page Size", 1, 200, 1
        )


def _render_edit_logging(ctx: AppContext, state: ConfigState) -> None:
    with primitives.column(gap="sm"):
        ui.label("Logging").classes(LayoutClass.KV_TITLE)
        render_text_field(
            state,
            _LOGGING_FILE_PATH_KEY,
            "Log File Path",
            fallback=str(ctx.config.logging.file_path),
        )
        with ui.element("div").classes(LayoutClass.CONFIG_GRID_2):
            render_number_field(
                state, "logging.max_size_mb", "Max Log Size (MB)", 1, 50, 1
            )
            render_number_field(state, "logging.backup_count", "Backup Files", 1, 10, 1)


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
                render_number_field(state, *spec)

    render_edit_trends(state)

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
        primitives.separator()
        _render_edit_logging(ctx, state)


def _render_api_key_help_popover() -> None:
    btn = primitives.icon_button(
        "info_outline", tooltip="Where to generate LLM API keys"
    )
    with btn, ui.menu().classes("p-3"):
        with primitives.column(gap="xs", full_width=False).classes("min-w-[230px]"):
            primitives.heading("Get an LLM API Key", level=2)
            for spec in LLM_PROVIDER_SPECS:
                if not spec.requires_api_key or not spec.api_key_url:
                    continue
                with primitives.row(full_width=False, gap="xs"):
                    primitives.icon("open_in_new", size="xs", color=ThemeColor.PRIMARY)
                    ui.link(spec.label, spec.api_key_url, new_tab=True).classes(
                        "text-xs text-primary"
                    )
            primitives.text("Keys are stored locally in secrets.toml.", tone="muted")


def _render_local_model_help_popover() -> None:
    btn = primitives.icon_button("memory", tooltip="How to use local models (Ollama)")
    with btn, ui.menu().classes("p-3"):
        with primitives.column(gap="xs", full_width=False).classes("max-w-[280px]"):
            primitives.heading("Local Models (Ollama)", level=2)
            primitives.text("Run models locally without an API key:", tone="muted")
            with primitives.row(full_width=False, gap="xs"):
                primitives.icon("open_in_new", size="xs", color=ThemeColor.PRIMARY)
                ui.link(
                    "1. Install Ollama", _OLLAMA_SPEC.api_key_url, new_tab=True
                ).classes("text-xs text-primary")
            primitives.text("2. Pull a model: ollama pull llama3.2", tone="mono")
            primitives.text(
                "3. Click Edit, choose Ollama (Local), and pick or type your model "
                f"(default URL: {_OLLAMA_SPEC.default_base_url}).",
                tone="muted",
            )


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
    with primitives.column(gap="xs"):
        with primitives.row(justify="between", align="center", wrap=True):
            with primitives.row(full_width=False, gap="sm", wrap=True):
                primitives.heading("Configuration", level=1)
                primitives.pill(status_text, tone=status_tone)
                # Shown so testers can paste their exact version into bug reports.
                primitives.text(f"v{version(APP_NAME)}", tone="mono")

            with primitives.row(
                full_width=False, justify="end", gap="xs", shrink=True
            ).classes("ml-auto"):
                _render_local_model_help_popover()
                _render_api_key_help_popover()
                if state.mode == "view":
                    primitives.button(
                        "Hide Secrets" if state.reveal_secrets else "Show Secrets",
                        icon="visibility_off" if state.reveal_secrets else "visibility",
                        variant="flat",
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

        # Render the full config path on its own row so long paths never wrap against header buttons.
        with primitives.row(gap="xs", wrap=True):
            primitives.text(str(state.resolved_path), tone="mono", break_all=True)
            render_env_badge(state, "config_path")


def build_config_tab(
    ctx: AppContext, toml_path: Path | None = None
) -> Callable[[], None]:
    state = ConfigState(
        resolved_path=resolve_config_path(toml_path),
        secrets_path=resolve_secrets_path(),
        env_overrides=detect_env_overrides(),
    )
    tasks = TaskTracker()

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

    async def _reembed_archive_after_model_change() -> None:
        if ctx.offline or body_box.is_deleted:
            return
        model_name = ctx.config.embedding.model_name
        with body_box:
            notice = ui.notification(
                f"Re-embedding posts for {model_name}...",
                spinner=True,
                timeout=None,
                type="info",
            )
            try:
                updated = await layout.run_with_embedding_feedback(
                    ctx,
                    lambda: ctx.post_store_manager.reembed_stale_posts(model_name),
                )
            except Exception as exc:
                if not body_box.is_deleted:
                    with body_box:
                        primitives.notify(
                            f"Re-embedding failed: {exc}", type="negative"
                        )
                return
            finally:
                if not notice.is_deleted:
                    with suppress(RuntimeError):
                        notice.dismiss()

        ctx.notify_posts_changed()
        if updated > 0 and not body_box.is_deleted:
            with body_box:
                primitives.notify(
                    f"Updated embeddings for {updated} post(s).", type="positive"
                )

    def on_save() -> None:
        embedding_changed = state.embedding_model_changed(ctx.config)
        result = apply_config_save(ctx, state)
        # Notify before render(): header_card.clear() deletes the Save button's
        # parent row, which invalidates ui.context.slot for subsequent ui.notify().
        primitives.notify(result.message, type=result.tone)
        render()
        if result.ok and embedding_changed and not ctx.offline:
            tasks.schedule(_reembed_archive_after_model_change())

    def on_config_changed(_cfg: AppConfig, _changed: frozenset[str]) -> None:
        state.sync_env_overrides(detect_env_overrides())
        # Never re-render while editing so external reloads cannot wipe unsaved inputs.
        if state.mode == "view":
            render()

    unsubscribe = ctx.subscribe_config_changed(on_config_changed)

    def _cleanup() -> None:
        unsubscribe()
        tasks.cancel_all()

    layout.on_client_delete(_cleanup)

    render()
    return open_edit_mode
