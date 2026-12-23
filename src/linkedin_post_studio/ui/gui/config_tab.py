"""NiceGUI Configuration tab with single-column View <-> Edit flow.

View mode renders active settings across AI Writer, AI Researcher, Drafting, Trends, and a
collapsed Advanced Settings drawer; Edit mode binds controls to an isolated
``ConfigState`` buffer. Env-overridden fields show lock badges and stay read-only, while
``AppContext`` config-change events keep View mode reactively synchronized across tabs.
"""

from __future__ import annotations

from collections.abc import Callable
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
    render_kv_row,
    render_number_field,
    render_select_field,
    render_text_field,
)
from linkedin_post_studio.ui.gui.config_llm_card import render_edit_llm_section
from linkedin_post_studio.ui.gui.config_state import (
    DEVICE_OPTIONS,
    LLM_PROVIDERS,
    LLM_SECTIONS,
    ConfigState,
    LlmSection,
    apply_config_save,
    embedding_model_options,
    format_config_value,
    split_llm_model,
)
from linkedin_post_studio.ui.gui.config_trends_card import (
    render_edit_trends,
    render_view_trends,
)
from linkedin_post_studio.ui.gui.helpers import TaskTracker
from linkedin_post_studio.ui.gui.styles import LayoutClass, Props, ThemeColor

_EMBEDDING_PRESETS = {p.model_name: p for p in EMBEDDING_MODEL_PRESETS}
_OLLAMA_SPEC = next(spec for spec in LLM_PROVIDER_SPECS if spec.id == "ollama")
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


def _display_llm_value(
    cfg: AppConfig, state: ConfigState, section_name: str, field_name: str, raw: object
) -> str | None:
    if field_name == "model":
        provider, model_name = split_llm_model(str(raw))
        if provider in LLM_PROVIDERS and model_name:
            return f"{LLM_PROVIDERS[provider]} — {model_name}"
        return str(raw) or "—"
    if field_name == "api_key":
        section_cfg = getattr(cfg, section_name)
        if not section_cfg.requires_api_key:
            return "Not required (local)"
        return format_config_value("api_key", raw, reveal_secrets=state.reveal_secrets)
    if field_name == "base_url":
        return getattr(cfg, section_name).resolved_base_url or "—"
    return None


def _display_value(cfg: AppConfig, state: ConfigState, field_key: str) -> str:
    section_name, field_name = field_key.split(".", 1)
    raw = getattr(getattr(cfg, section_name), field_name)
    if section_name in LLM_SECTIONS:
        llm_val = _display_llm_value(cfg, state, section_name, field_name, raw)
        if llm_val is not None:
            return llm_val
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
        render_kv_row(
            state,
            label,
            field_key,
            _display_value(cfg, state, field_key),
            mono=field_key in _MONO_FIELDS,
        )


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
            render_edit_llm_section(ctx, state, section)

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
    btn = primitives.icon_button("info_outline")
    with (
        btn,
        ui.menu().classes("p-3"),
        primitives.column(gap="xs", full_width=False).classes("min-w-[230px]"),
    ):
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
    btn = primitives.icon_button("memory")
    with (
        btn,
        ui.menu().classes("p-3"),
        primitives.column(gap="xs", full_width=False).classes("max-w-[280px]"),
    ):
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
                        on_click=on_toggle_secrets,
                    )
                    primitives.button(
                        "Edit",
                        icon="edit",
                        variant="primary",
                        on_click=on_edit,
                    )
                else:
                    primitives.button(
                        "Cancel",
                        icon="close",
                        variant="outline",
                        on_click=on_cancel,
                    )
                    primitives.button(
                        "Save",
                        icon="check",
                        variant="primary",
                        on_click=on_save,
                    )

        # Render the full config path on its own row so long paths never wrap against header buttons.
        with primitives.row(gap="xs", wrap=True):
            primitives.text(str(state.resolved_path), tone="mono", break_all=True)
            render_env_badge(state, "config_path")


class _ConfigTabController:
    """Owns the Configuration tab state, subscriptions, and view/edit lifecycle."""

    def __init__(self, ctx: AppContext, toml_path: Path | None = None) -> None:
        self._ctx = ctx
        self._state = ConfigState(
            resolved_path=resolve_config_path(toml_path),
            secrets_path=resolve_secrets_path(),
            env_overrides=detect_env_overrides(),
        )
        self._tasks = TaskTracker()

        with ui.column().classes(LayoutClass.CONFIG_CONTAINER):
            self._header_card = layout.panel_card(size="sm")
            self._body_box = primitives.column(scroll=True)

        self._unsubscribe = ctx.subscribe_config_changed(self._on_config_changed)
        layout.on_client_delete(self._cleanup)
        self._render()

    def _cleanup(self) -> None:
        self._unsubscribe()
        self._tasks.cancel_all()

    def _render(self) -> None:
        if self._header_card.is_deleted or self._body_box.is_deleted:
            return
        self._header_card.clear()
        with self._header_card:
            _render_header(
                self._ctx,
                self._state,
                on_toggle_secrets=self._on_toggle_secrets,
                on_edit=self.open_edit_mode,
                on_cancel=self._on_cancel,
                on_save=self._on_save,
            )

        self._body_box.clear()
        with self._body_box:
            if self._state.mode == "edit":
                _render_edit_mode(self._ctx, self._state)
            else:
                _render_view_mode(self._ctx, self._state)

    def _on_toggle_secrets(self) -> None:
        self._state.toggle_secrets()
        self._render()

    def open_edit_mode(self) -> None:
        if self._state.mode == "edit":
            return
        self._state.sync_env_overrides(detect_env_overrides())
        self._state.enter_edit(self._ctx.config)
        self._render()

    def _on_cancel(self) -> None:
        self._state.cancel_edit()
        self._render()

    async def _reembed_archive_after_model_change(self) -> None:
        updated = await layout.reembed_stale_posts_with_feedback(
            self._ctx,
            self._body_box,
            message=f"Re-embedding posts for {self._ctx.config.embedding.model_name}...",
            error_prefix="Re-embedding failed",
        )
        if updated is None:
            return
        self._ctx.notify_posts_changed()
        if updated > 0 and not self._body_box.is_deleted:
            primitives.notify_in(
                self._body_box,
                f"Updated embeddings for {updated} post(s).",
                type="positive",
            )

    def _on_save(self) -> None:
        embedding_changed = self._state.embedding_model_changed(self._ctx.config)
        result = apply_config_save(self._ctx, self._state)
        # Notify before render(): header_card.clear() deletes the Save button's
        # parent row, which invalidates ui.context.slot for subsequent ui.notify().
        primitives.notify(result.message, type=result.tone)
        self._render()
        if result.ok and embedding_changed and not self._ctx.offline:
            self._tasks.schedule(self._reembed_archive_after_model_change())

    def _on_config_changed(self, _cfg: AppConfig, _changed: frozenset[str]) -> None:
        self._state.sync_env_overrides(detect_env_overrides())
        # Never re-render while editing so external reloads cannot wipe unsaved inputs.
        if self._state.mode == "view":
            self._render()


def build_config_tab(
    ctx: AppContext, toml_path: Path | None = None
) -> Callable[[], None]:
    return _ConfigTabController(ctx, toml_path).open_edit_mode
