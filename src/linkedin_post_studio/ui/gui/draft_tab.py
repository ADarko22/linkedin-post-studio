from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from nicegui import ui

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.config import AppConfig, ConfigurationError
from linkedin_post_studio.domain.drafting import (
    DraftContext,
    DraftGenerationError,
    DraftRequest,
)
from linkedin_post_studio.domain.post import PostOrigin, PostStatus
from linkedin_post_studio.ui.gui import editor_toolbar, layout, primitives
from linkedin_post_studio.ui.gui.draft_context_dialog import DraftContextDialog
from linkedin_post_studio.ui.gui.draft_context_state import GuiDraftSession
from linkedin_post_studio.ui.gui.draft_history_state import (
    DEFAULT_TARGET_WORDS,
    MAX_TARGET_WORDS,
    MIN_TARGET_WORDS,
    WORD_COUNT_STEP,
    DraftHistoryState,
)
from linkedin_post_studio.ui.gui.formatting import ORIGIN_LABELS, STATUS_LABELS
from linkedin_post_studio.ui.gui.helpers import (
    TaskTracker,
    run_blocking,
    run_cancellable_blocking,
)
from linkedin_post_studio.ui.gui.styles import LayoutClass, ThemeColor
from linkedin_post_studio.use_case.trends.keyword_extractor import (
    extract_trend_keywords,
)


class _SavePostDialog:
    """Modal dialog for choosing PostStatus and PostOrigin before saving a draft."""

    def __init__(self, on_confirm: Callable[[], Awaitable[None]]) -> None:
        with layout.modal_dialog(size="md") as (self._dialog, _):
            layout.modal_header("Save Post", on_close=self._dialog.close)
            with primitives.column(gap="md"):
                with primitives.column(gap="xs"):
                    primitives.text("Status", tone="muted")
                    self._status_toggle = primitives.toggle_group(
                        {
                            PostStatus.DRAFT.value: STATUS_LABELS[PostStatus.DRAFT],
                            PostStatus.PUBLISHED.value: STATUS_LABELS[
                                PostStatus.PUBLISHED
                            ],
                        },
                        value=PostStatus.DRAFT.value,
                    )
                with primitives.column(gap="xs"):
                    primitives.text("Source", tone="muted")
                    self._origin_toggle = primitives.toggle_group(
                        {
                            PostOrigin.AI_DRAFT.value: ORIGIN_LABELS[
                                PostOrigin.AI_DRAFT
                            ],
                            PostOrigin.AI_EDIT.value: ORIGIN_LABELS[PostOrigin.AI_EDIT],
                            PostOrigin.HUMAN.value: ORIGIN_LABELS[PostOrigin.HUMAN],
                        },
                        value=PostOrigin.HUMAN.value,
                    )
            with primitives.row(justify="end", gap="sm"):
                cancel_btn = primitives.button(
                    "Cancel",
                    variant="flat",
                    on_click=self._dialog.close,
                )
                confirm_btn = primitives.button(
                    "Save Post",
                    icon="save",
                    variant="primary",
                    on_click=on_confirm,
                )
        self.action_buttons: list[ui.button] = [confirm_btn, cancel_btn]

    @property
    def selected_status(self) -> PostStatus:
        return PostStatus(str(self._status_toggle.value or PostStatus.DRAFT.value))

    @property
    def selected_origin(self) -> PostOrigin:
        return PostOrigin(str(self._origin_toggle.value or PostOrigin.HUMAN.value))

    def open(self, default_origin: PostOrigin) -> None:
        self._status_toggle.set_value(PostStatus.DRAFT.value)
        self._origin_toggle.set_value(default_origin.value)
        self._dialog.open()

    def close(self) -> None:
        self._dialog.close()


def _render_draft_history_row(
    history_row: ui.row,
    hist_state: DraftHistoryState,
    on_select: Callable[[int], None],
) -> None:
    history_row.clear()
    if not hist_state.history:
        history_row.set_visibility(False)
        return
    history_row.set_visibility(True)
    with history_row:
        primitives.text("History:", tone="muted", shrink=True)
        for idx, entry in enumerate(hist_state.history):
            active = idx == hist_state.active
            lbl = f"#{idx + 1}" + (" ✓" if entry.saved else "")
            btn = primitives.button(
                lbl,
                variant="primary" if active else "outline",
                size="xs",
                on_click=lambda _, i=idx: on_select(i),
            )
            v_cnt = len(entry.context.voice_selections)
            k_cnt = len(entry.context.knowledge_selections)
            t_cnt = len(entry.context.trend_items)
            btn.tooltip(
                f"Context: {v_cnt}V · {k_cnt}K · {t_cnt}T · {entry.context.target_word_count}w"
            )


class _DraftTabController:
    """Owns the Draft tab layout, AI generation, history, saving, and subscriptions."""

    def __init__(
        self,
        ctx: AppContext,
        *,
        on_open_settings: Callable[[], None] | None = None,
        session: GuiDraftSession | None = None,
        on_activity: layout.ActivityCallback | None = None,
    ) -> None:
        self._ctx = ctx
        self._on_open_settings = on_open_settings
        self._on_activity = on_activity
        self._draft_session = (
            session if session is not None else GuiDraftSession.from_config(ctx.config)
        )
        self._ctx_state = self._draft_session.ctx_state
        self._hist_state = self._draft_session.hist_state
        self._ctx_state.sync_config(ctx.config)
        self._hist_state.sync_config(ctx.config)
        self._active_db_path = ctx.config.storage.db_path
        self._gen_stop_signal: asyncio.Event | None = None
        self._tasks = TaskTracker()

        self._build_layout()
        self._setup_dialogs()
        self._wire_events()

    def _build_layout(self) -> None:
        with layout.page_container():
            self._api_key_banner = layout.api_key_warning_banner(
                "No LLM API key configured. Add your API key in Configuration to generate drafts.",
                self._on_open_settings,
            )
            self._api_key_banner.set_visibility(
                not self._ctx.config.writer_llm.is_configured and not self._ctx.offline
            )
            with layout.split_workspace(ratio="2:3"):
                self._build_idea_panel()
                self._build_draft_panel()

    def _build_idea_panel(self) -> None:
        with layout.panel_card(size="fill"):
            with primitives.row(justify="between", shrink=True):
                primitives.heading("Idea", level=1)
                self._ctx_btn = (
                    ui.element("button")
                    .props("type=button")
                    .classes(LayoutClass.CTX_TRIGGER)
                )
                with self._ctx_btn:
                    primitives.icon("tune", size="16px", color=ThemeColor.PRIMARY)
                    ui.label("Draft Context").classes("font-medium whitespace-nowrap")
                    self._ctx_chip = primitives.badge(
                        self._ctx_state.chip_summary(),
                        color=ThemeColor.NEUTRAL_BADGE,
                        shrink=True,
                    )

            self._idea_area = primitives.textarea(
                value=self._draft_session.idea_text,
                placeholder="Write your idea or angle...",
                fill=True,
            )
            self._idea_area.on_value_change(
                lambda e: setattr(self._draft_session, "idea_text", e.value or "")
            )

            self._ctx_dialog = DraftContextDialog(
                self._ctx,
                self._ctx_state,
                get_idea=lambda: (self._idea_area.value or "").strip(),
                get_target_word_count=lambda: int(
                    self._words_input.value or DEFAULT_TARGET_WORDS
                ),
                on_change=self._sync_chip,
                on_open_settings=self._on_open_settings,
                on_activity=self._on_activity,
            )
            self._ctx_btn.on("click", self._ctx_dialog.open)

            with primitives.row(justify="between", wrap=True, shrink=True):
                self._words_input = primitives.number_input(
                    "Words",
                    value=self._draft_session.target_word_count,
                    min_val=MIN_TARGET_WORDS,
                    max_val=MAX_TARGET_WORDS,
                    step=WORD_COUNT_STEP,
                    width="xs",
                )
                self._words_input.on_value_change(
                    lambda e: setattr(
                        self._draft_session,
                        "target_word_count",
                        int(e.value or DEFAULT_TARGET_WORDS),
                    )
                )
                with primitives.row(full_width=False, gap="xs", shrink=True):
                    self._build_btn = primitives.button(
                        "Context",
                        icon="library_books",
                        variant="outline",
                    )
                    self._gen_btn = primitives.button(
                        "Generate with AI",
                        icon="auto_awesome",
                        variant="primary",
                    ).classes(LayoutClass.BTN_AI)

    def _build_draft_panel(self) -> None:
        with layout.panel_card(size="fill"):
            with primitives.row(justify="between", shrink=True):
                with primitives.row(full_width=False, gap="sm", shrink=True):
                    primitives.heading("Draft", level=1)
                    self._status_lbl = primitives.text("", tone="mono")
                self._new_draft_btn = primitives.button(
                    "New Draft",
                    icon="restart_alt",
                    variant="flat",
                    size="sm",
                ).classes(LayoutClass.SHRINK_0)

            self._history_row = primitives.row(wrap=True, gap="xs", shrink=True)
            self._history_row.set_visibility(False)
            self._gen_activity_bar = layout.AiActivityBar(
                on_stop=self._on_stop_generate
            )

            self._editor = primitives.textarea(
                value=self._draft_session.draft_text,
                placeholder="Generated draft appears here...",
                fill=True,
            )
            with primitives.row(justify="between", wrap=True, shrink=True):
                with primitives.row(full_width=False, gap="xs", shrink=True):
                    self._use_idea_btn = primitives.button(
                        "Use as Idea",
                        icon="north_west",
                        variant="flat",
                    )
                    self._use_idea_btn.set_enabled(False)
                    editor_toolbar.formatting_toolbar(self._editor)
                with primitives.row(full_width=False, gap="xs", shrink=True):
                    self._save_btn = primitives.button(
                        "Save",
                        icon="save",
                        variant="primary",
                    )
                    self._save_btn.set_enabled(False)

    def _setup_dialogs(self) -> None:
        self._save_dialog = _SavePostDialog(on_confirm=self._on_confirm_save)
        self._reset_dialog, confirm_reset_btn, _ = layout.confirm_dialog(
            "Start a new draft?",
            "Clears your current idea, draft text, selected context, and draft history. "
            "Saved posts in your archive are untouched.",
            "Clear Draft",
            icon="restart_alt",
        )
        confirm_reset_btn.on_click(self._on_confirm_reset)

    def _wire_events(self) -> None:
        self._unsubscribe_config = self._ctx.subscribe_config_changed(
            self._on_config_changed
        )
        self._unsubscribe_posts = self._ctx.subscribe_posts_changed(
            self._on_posts_changed
        )
        layout.on_client_delete(self._cleanup)

        self._build_btn.on_click(self._on_build)
        self._gen_btn.on_click(self._on_generate)
        self._use_idea_btn.on_click(self._on_use_idea)
        self._save_btn.on_click(self._open_save_dialog)
        self._new_draft_btn.on_click(self._on_new_draft)
        self._editor.on_value_change(lambda _: self._on_editor_change())

        self._sync_chip()
        self._sync_editor_actions()
        if self._hist_state.history:
            self._render_history()
            self._sync_status()

    def _cleanup(self) -> None:
        self._unsubscribe_config()
        self._unsubscribe_posts()
        self._tasks.cancel_all()

    def _on_stop_generate(self) -> None:
        if self._gen_stop_signal is not None:
            self._gen_stop_signal.set()

    def _sync_chip(self) -> None:
        has_sel = self._ctx_state.has_any_selection()
        self._ctx_chip.set_text(self._ctx_state.chip_summary())
        primitives.set_badge_color(
            self._ctx_chip,
            ThemeColor.PRIMARY if has_sel else ThemeColor.NEUTRAL_BADGE,
        )
        if has_sel:
            self._ctx_btn.classes(add=LayoutClass.CTX_TRIGGER_ACTIVE)
        else:
            self._ctx_btn.classes(remove=LayoutClass.CTX_TRIGGER_ACTIVE)

    def _sync_editor_actions(self) -> None:
        has_text = bool((self._editor.value or "").strip())
        self._save_btn.set_enabled(has_text)
        self._use_idea_btn.set_enabled(has_text)

    def _sync_status(self) -> None:
        self._status_lbl.set_text(
            self._hist_state.active_status_text(self._editor.value or "")
        )

    def _on_editor_change(self) -> None:
        self._draft_session.draft_text = self._editor.value or ""
        self._sync_status()
        self._sync_editor_actions()

    def _render_history(self) -> None:
        _render_draft_history_row(
            self._history_row, self._hist_state, self._pick_history
        )

    def _pick_history(self, index: int) -> None:
        selected_entry = self._hist_state.select_history(
            index, self._editor.value or ""
        )
        self._ctx_state.restore_context(selected_entry.context)
        self._editor.set_value(selected_entry.text)
        if selected_entry.context.target_word_count > 0:
            self._words_input.set_value(selected_entry.context.target_word_count)
        self._ctx_dialog.refresh()
        self._render_history()
        self._sync_status()
        self._sync_editor_actions()

    async def _run_build_task(self, idea: str, target_word_count: int) -> None:
        should_extract = not self._ctx_state.trend_keywords_edited

        def _create_context_and_keywords() -> tuple[DraftContext, list[str]]:
            built_ctx = self._ctx.draft_context_service.create_context(
                idea=idea,
                target_word_count=target_word_count,
            )
            extracted_keywords = (
                extract_trend_keywords(idea, self._ctx.embedding_generator)
                if should_extract
                else []
            )
            return built_ctx, extracted_keywords

        try:
            draft_ctx, keywords = await layout.run_with_embedding_feedback(
                self._ctx,
                _create_context_and_keywords,
            )
        except Exception as exc:
            if not self._build_btn.is_deleted:
                primitives.notify(f"Failed to build context: {exc}", type="negative")
            return
        if self._build_btn.is_deleted:
            return
        self._ctx_state.merge_auto(draft_ctx)
        if should_extract:
            self._ctx_state.prefill_trend_keywords(keywords)
        self._ctx_dialog.refresh()
        self._ctx_dialog.open(focus_actionable=True)

    async def _on_build(self) -> None:
        idea = (self._idea_area.value or "").strip()
        if not idea:
            primitives.notify("Write an idea first.", type="warning")
            return
        target_word_count = int(self._words_input.value or DEFAULT_TARGET_WORDS)
        await layout.run_with_disabled(
            [self._build_btn, self._new_draft_btn],
            lambda: self._run_build_task(idea, target_word_count),
        )

    def _notify_generation_error(self, exc: Exception) -> None:
        if self._editor.is_deleted:
            return
        self._sync_status()
        if isinstance(exc, ConfigurationError):
            message = f"{exc} {exc.hint}" if exc.hint else str(exc)
            primitives.notify_in(self._editor, message, type="warning", timeout=8000)
            return
        if isinstance(exc, DraftGenerationError):
            message = str(exc) or "Draft generation failed. Please try again."
            primitives.notify_in(self._editor, message, type="negative", timeout=8000)
            return
        primitives.notify_in(self._editor, f"Unexpected error: {exc}", type="negative")

    async def _run_generate_task(self, idea: str, model_label: str) -> None:
        stop_signal = asyncio.Event()
        self._gen_stop_signal = stop_signal
        self._gen_activity_bar.start(f"Generating draft with {model_label}...")
        if self._on_activity is not None:
            self._on_activity("draft", "Drafting...")
        try:
            draft_ctx = self._ctx_state.build_draft_context(
                int(self._words_input.value or DEFAULT_TARGET_WORDS)
            )
            draft, stopped = await run_cancellable_blocking(
                lambda: self._ctx.draft_service.compose(
                    DraftRequest(idea=idea, context=draft_ctx)
                ),
                ctx=self._ctx,
                stop_signal=stop_signal,
            )
        except Exception as exc:
            self._notify_generation_error(exc)
            return
        finally:
            self._gen_stop_signal = None
            self._gen_activity_bar.stop()
            if self._on_activity is not None:
                self._on_activity("draft", None)

        if stopped or draft is None:
            primitives.notify_in(self._editor, "Draft generation stopped.", type="info")
            return
        if self._editor.is_deleted:
            return
        self._hist_state.record_draft(draft, draft_ctx)
        self._editor.set_value(draft.generated_content)
        self._sync_editor_actions()
        self._render_history()
        self._sync_status()
        primitives.notify_in(self._editor, "Draft generated.", type="positive")

    async def _on_generate(self) -> None:
        idea = (self._idea_area.value or "").strip()
        if not idea:
            primitives.notify("Write an idea first.", type="warning")
            return
        self._hist_state.sync_active_text(self._editor.value or "")
        model_label = self._ctx.config.writer_llm.model or "AI"
        await layout.run_with_disabled(
            [self._gen_btn, self._build_btn, self._new_draft_btn],
            lambda: self._run_generate_task(idea, model_label),
            loading=False,
        )

    def _on_use_idea(self) -> None:
        txt = (self._editor.value or "").strip()
        if not txt:
            primitives.notify("No draft text.", type="warning")
            return
        self._idea_area.set_value(txt)
        primitives.notify("Copied draft to Idea.", type="info")

    def _open_save_dialog(self) -> None:
        if not (self._editor.value or "").strip():
            primitives.notify("Draft cannot be empty.", type="warning")
            return
        self._save_dialog.open(
            self._hist_state.default_origin_for_text(self._editor.value or "")
        )

    async def _on_confirm_save(self) -> None:
        try:
            post, saved_label = self._hist_state.prepare_post_for_save(
                self._editor.value or "",
                self._save_dialog.selected_status,
                origin=self._save_dialog.selected_origin,
            )
        except ValueError as exc:
            primitives.notify(str(exc), type="warning")
            return
        target_entry = self._hist_state.current()

        async def _save() -> None:
            try:
                await layout.run_with_embedding_feedback(
                    self._ctx, lambda: self._ctx.post_store_manager.save_post(post)
                )
            except Exception as exc:
                if not self._editor.is_deleted:
                    primitives.notify(f"Failed to save post: {exc}", type="negative")
                return
            if target_entry is not None:
                self._hist_state.mark_entry_saved(target_entry, saved_label)
            self._ctx.notify_posts_changed()
            if self._editor.is_deleted:
                return
            primitives.notify(f"Saved ({saved_label}).", type="positive")
            self._save_dialog.close()
            self._render_history()
            self._sync_status()

        await layout.run_with_disabled(self._save_dialog.action_buttons, _save)

    def _on_new_draft(self) -> None:
        if not self._draft_session.has_content():
            primitives.notify("Workspace is already clean.", type="info")
            return
        self._reset_dialog.open()

    def _on_confirm_reset(self) -> None:
        self._draft_session.reset()
        self._idea_area.set_value("")
        self._editor.set_value("")
        self._words_input.set_value(DEFAULT_TARGET_WORDS)
        self._ctx_dialog.clear_search()
        self._ctx_dialog.refresh()
        self._sync_chip()
        self._render_history()
        self._sync_status()
        self._sync_editor_actions()
        self._reset_dialog.close()
        primitives.notify("Started a new draft.", type="info")

    def _on_config_changed(self, new_cfg: AppConfig, changed: frozenset[str]) -> None:
        if any(w.is_deleted for w in (self._api_key_banner, self._ctx_chip)):
            return
        if "writer_llm" in changed:
            self._api_key_banner.set_visibility(
                not new_cfg.writer_llm.is_configured and not self._ctx.offline
            )
        if "drafting" in changed:
            self._ctx_state.sync_config(new_cfg)
            self._hist_state.sync_config(new_cfg)
            self._ctx_dialog.refresh()
        if "researcher_llm" in changed or "trends" in changed:
            self._ctx_dialog.sync_config()
        if "storage" in changed and new_cfg.storage.db_path != self._active_db_path:
            self._active_db_path = new_cfg.storage.db_path
            self._ctx_dialog.clear_search()

    async def _sync_posts_after_change(self) -> None:
        if self._ctx_chip.is_deleted:
            return
        ids = {
            item.post.id for item in self._ctx_state.voice + self._ctx_state.knowledge
        }
        if ids:
            stored = await run_blocking(
                lambda: {pid: self._ctx.post_storage.get(pid) for pid in ids},
                ctx=self._ctx,
            )
            if self._ctx_chip.is_deleted:
                return
            if self._ctx_state.sync_stored_posts(stored):
                self._ctx_dialog.refresh()
        self._ctx_dialog.refresh_open_search()

    def _on_posts_changed(self) -> None:
        if self._ctx_chip.is_deleted:
            return
        self._tasks.schedule(self._sync_posts_after_change())


def build_draft_tab(
    ctx: AppContext,
    on_open_settings: Callable[[], None] | None = None,
    session: GuiDraftSession | None = None,
    on_activity: layout.ActivityCallback | None = None,
) -> None:
    _DraftTabController(
        ctx,
        on_open_settings=on_open_settings,
        session=session,
        on_activity=on_activity,
    )
