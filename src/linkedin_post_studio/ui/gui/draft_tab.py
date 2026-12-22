from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.config import AppConfig, ConfigurationError
from linkedin_post_studio.domain.drafting import (
    Draft,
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
from linkedin_post_studio.ui.gui.helpers import TaskTracker, run_blocking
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


def build_draft_tab(
    ctx: AppContext,
    on_open_settings: Callable[[], None] | None = None,
    session: GuiDraftSession | None = None,
    on_activity: layout.ActivityCallback | None = None,
) -> None:
    draft_session = (
        session if session is not None else GuiDraftSession.from_config(ctx.config)
    )
    ctx_state = draft_session.ctx_state
    hist_state = draft_session.hist_state
    ctx_state.sync_config(ctx.config)
    hist_state.sync_config(ctx.config)
    active_db_path = ctx.config.storage.db_path

    def sync_chip() -> None:
        has_sel = ctx_state.has_any_selection()
        ctx_chip.set_text(ctx_state.chip_summary())
        primitives.set_badge_color(
            ctx_chip,
            ThemeColor.PRIMARY if has_sel else ThemeColor.NEUTRAL_BADGE,
        )
        if has_sel:
            ctx_btn.classes(add=LayoutClass.CTX_TRIGGER_ACTIVE)
        else:
            ctx_btn.classes(remove=LayoutClass.CTX_TRIGGER_ACTIVE)

    with layout.page_container():
        api_key_banner = layout.api_key_warning_banner(
            "No LLM API key configured. Add your API key in Configuration to generate drafts.",
            on_open_settings,
        )
        api_key_banner.set_visibility(
            not ctx.config.writer_llm.is_configured and not ctx.offline
        )

        with layout.split_workspace(ratio="2:3"):
            with layout.panel_card(size="fill"):
                with primitives.row(justify="between", shrink=True):
                    primitives.heading("Idea", level=1)
                    ctx_btn = (
                        ui.element("button")
                        .props("type=button")
                        .classes(LayoutClass.CTX_TRIGGER)
                    )
                    ctx_btn.tooltip(
                        "Open Draft Context Studio (Voice, Knowledge & Trends)"
                    )
                    with ctx_btn:
                        primitives.icon("tune", size="16px", color=ThemeColor.PRIMARY)
                        ui.label("Draft Context").classes(
                            "font-medium whitespace-nowrap"
                        )
                        ctx_chip = primitives.badge(
                            ctx_state.chip_summary(),
                            color=ThemeColor.NEUTRAL_BADGE,
                            shrink=True,
                        )

                idea_area = primitives.textarea(
                    value=draft_session.idea_text,
                    placeholder="Write your idea or angle...",
                    fill=True,
                )
                idea_area.on_value_change(
                    lambda e: setattr(draft_session, "idea_text", e.value or "")
                )

                ctx_dialog = DraftContextDialog(
                    ctx,
                    ctx_state,
                    get_idea=lambda: (idea_area.value or "").strip(),
                    get_target_word_count=lambda: int(
                        words_input.value or DEFAULT_TARGET_WORDS
                    ),
                    on_change=sync_chip,
                    on_open_settings=on_open_settings,
                    on_activity=on_activity,
                )
                ctx_btn.on("click", ctx_dialog.open)

                with primitives.row(justify="between", wrap=True, shrink=True):
                    words_input = primitives.number_input(
                        "Words",
                        value=draft_session.target_word_count,
                        min_val=MIN_TARGET_WORDS,
                        max_val=MAX_TARGET_WORDS,
                        step=WORD_COUNT_STEP,
                        width="xs",
                    )
                    words_input.on_value_change(
                        lambda e: setattr(
                            draft_session,
                            "target_word_count",
                            int(e.value or DEFAULT_TARGET_WORDS),
                        )
                    )
                    with primitives.row(full_width=False, gap="xs", shrink=True):
                        build_btn = primitives.button(
                            "Context",
                            icon="library_books",
                            variant="outline",
                            tooltip="Suggest Voice & Knowledge posts from archive",
                        )
                        gen_btn = primitives.button(
                            "Generate with AI",
                            icon="auto_awesome",
                            variant="primary",
                            tooltip="Generate LinkedIn post draft with AI",
                        ).classes(LayoutClass.BTN_AI)

            with layout.panel_card(size="fill"):
                with primitives.row(justify="between", shrink=True):
                    with primitives.row(full_width=False, gap="sm", shrink=True):
                        primitives.heading("Draft", level=1)
                        status_lbl = primitives.text("", tone="mono")
                    new_draft_btn = primitives.button(
                        "New Draft",
                        icon="restart_alt",
                        variant="flat",
                        size="sm",
                        tooltip="Start a new draft (clears idea, draft, context & history)",
                    ).classes(LayoutClass.SHRINK_0)

                history_row = primitives.row(wrap=True, gap="xs", shrink=True)
                history_row.set_visibility(False)

                gen_stop_signal: asyncio.Event | None = None

                def _on_stop_generate() -> None:
                    if gen_stop_signal is not None:
                        gen_stop_signal.set()

                gen_activity_bar = layout.ai_activity_bar(on_stop=_on_stop_generate)

                editor = primitives.textarea(
                    value=draft_session.draft_text,
                    placeholder="Generated draft appears here...",
                    fill=True,
                )
                with primitives.row(justify="between", wrap=True, shrink=True):
                    with primitives.row(full_width=False, gap="xs", shrink=True):
                        use_idea_btn = primitives.button(
                            "Use as Idea",
                            icon="north_west",
                            variant="flat",
                            tooltip="Copy draft to Idea",
                        )
                        use_idea_btn.set_enabled(False)
                        editor_toolbar.formatting_toolbar(editor)
                    with primitives.row(full_width=False, gap="xs", shrink=True):
                        save_btn = primitives.button(
                            "Save",
                            icon="save",
                            variant="primary",
                            tooltip="Save post to archive",
                        )
                        save_btn.set_enabled(False)

    def sync_editor_actions() -> None:
        has_text = bool((editor.value or "").strip())
        save_btn.set_enabled(has_text)
        use_idea_btn.set_enabled(has_text)

    def sync_status() -> None:
        status_lbl.set_text(hist_state.active_status_text(editor.value or ""))

    def pick_history(index: int) -> None:
        selected_entry = hist_state.select_history(index, editor.value or "")
        ctx_state.restore_context(selected_entry.context)
        editor.set_value(selected_entry.text)
        if selected_entry.context.target_word_count > 0:
            words_input.set_value(selected_entry.context.target_word_count)
        ctx_dialog.refresh()
        render_history()
        sync_status()
        sync_editor_actions()

    def render_history() -> None:
        _render_draft_history_row(history_row, hist_state, pick_history)

    async def on_build() -> None:
        idea = (idea_area.value or "").strip()
        if not idea:
            primitives.notify("Write an idea first.", type="warning")
            return
        target_word_count = int(words_input.value or DEFAULT_TARGET_WORDS)

        async def _build() -> None:
            should_extract = not ctx_state.trend_keywords_edited

            def _create_context_and_keywords() -> tuple[DraftContext, list[str]]:
                built_ctx = ctx.draft_context_service.create_context(
                    idea=idea,
                    target_word_count=target_word_count,
                )
                extracted_keywords = (
                    extract_trend_keywords(idea, ctx.embedding_generator)
                    if should_extract
                    else []
                )
                return built_ctx, extracted_keywords

            try:
                draft_ctx, keywords = await layout.run_with_embedding_feedback(
                    ctx,
                    _create_context_and_keywords,
                )
            except Exception as exc:
                if build_btn.is_deleted:
                    return
                primitives.notify(f"Failed to build context: {exc}", type="negative")
                return
            if build_btn.is_deleted:
                return
            ctx_state.merge_auto(draft_ctx)
            if should_extract:
                ctx_state.prefill_trend_keywords(keywords)
            ctx_dialog.refresh()
            ctx_dialog.open(focus_actionable=True)

        await layout.run_with_disabled([build_btn, new_draft_btn], _build)

    def _notify_draft(message: str, **kwargs: Any) -> None:
        if editor.is_deleted:
            return
        with editor:
            primitives.notify(message, **kwargs)

    async def on_generate() -> None:
        nonlocal gen_stop_signal
        idea = (idea_area.value or "").strip()
        if not idea:
            primitives.notify("Write an idea first.", type="warning")
            return
        hist_state.sync_active_text(editor.value or "")
        model_label = ctx.config.writer_llm.model or "AI"

        async def _generate() -> None:
            nonlocal gen_stop_signal
            stop_signal = asyncio.Event()
            gen_stop_signal = stop_signal
            gen_activity_bar.start(f"Generating draft with {model_label}...")
            if on_activity is not None:
                on_activity("draft", "Drafting...")
            try:
                draft_ctx = ctx_state.build_draft_context(
                    int(words_input.value or DEFAULT_TARGET_WORDS)
                )
                compose_task = asyncio.create_task(
                    run_blocking(
                        lambda: ctx.draft_service.compose(
                            DraftRequest(idea=idea, context=draft_ctx)
                        ),
                        ctx=ctx,
                    )
                )
                stop_task = asyncio.create_task(stop_signal.wait())
                done, _ = await asyncio.wait(
                    {compose_task, stop_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if stop_task in done and compose_task not in done:
                    compose_task.add_done_callback(
                        lambda t: t.exception() if not t.cancelled() else None
                    )
                    _notify_draft("Draft generation stopped.", type="info")
                    return
                stop_task.cancel()
                draft: Draft = compose_task.result()
                if editor.is_deleted:
                    return
                hist_state.record_draft(draft, draft_ctx)
                editor.set_value(draft.generated_content)
                sync_editor_actions()
                render_history()
                sync_status()
                _notify_draft("Draft generated.", type="positive")
            except ConfigurationError as exc:
                if editor.is_deleted:
                    return
                message = f"{exc} {exc.hint}" if exc.hint else str(exc)
                sync_status()
                _notify_draft(message, type="warning", timeout=8000)
            except DraftGenerationError as exc:
                if editor.is_deleted:
                    return
                message = str(exc) or "Draft generation failed. Please try again."
                sync_status()
                _notify_draft(message, type="negative", timeout=8000)
            except Exception as exc:
                if editor.is_deleted:
                    return
                sync_status()
                _notify_draft(f"Unexpected error: {exc}", type="negative")
            finally:
                gen_stop_signal = None
                gen_activity_bar.stop()
                if on_activity is not None:
                    on_activity("draft", None)

        await layout.run_with_disabled(
            [gen_btn, build_btn, new_draft_btn], _generate, loading=False
        )

    def on_use_idea() -> None:
        txt = (editor.value or "").strip()
        if not txt:
            primitives.notify("No draft text.", type="warning")
            return
        idea_area.set_value(txt)
        primitives.notify("Copied draft to Idea.", type="info")

    def open_save_dialog() -> None:
        if not (editor.value or "").strip():
            primitives.notify("Draft cannot be empty.", type="warning")
            return
        save_dialog.open(hist_state.default_origin_for_text(editor.value or ""))

    async def on_confirm_save() -> None:
        try:
            post, saved_label = hist_state.prepare_post_for_save(
                editor.value or "",
                save_dialog.selected_status,
                origin=save_dialog.selected_origin,
            )
        except ValueError as exc:
            primitives.notify(str(exc), type="warning")
            return
        target_entry = hist_state.current()

        async def _save() -> None:
            try:
                await layout.run_with_embedding_feedback(
                    ctx, lambda: ctx.post_store_manager.save_post(post)
                )
            except Exception as exc:
                if editor.is_deleted:
                    return
                primitives.notify(f"Failed to save post: {exc}", type="negative")
                return
            if target_entry is not None:
                hist_state.mark_entry_saved(target_entry, saved_label)
            ctx.notify_posts_changed()
            if editor.is_deleted:
                return
            primitives.notify(f"Saved ({saved_label}).", type="positive")
            save_dialog.close()
            render_history()
            sync_status()

        await layout.run_with_disabled(save_dialog.action_buttons, _save)

    save_dialog = _SavePostDialog(on_confirm=on_confirm_save)

    with layout.modal_dialog(size="md", blur="blur(3px)") as (reset_dialog, _):
        primitives.heading("Start a new draft?", level=1)
        primitives.text(
            "Clears your current idea, draft text, selected context, and draft history. "
            "Saved posts in your archive are untouched.",
            tone="muted",
        )
        with primitives.row(justify="end", gap="sm"):
            primitives.button("Cancel", variant="flat", on_click=reset_dialog.close)
            confirm_reset_btn = primitives.button(
                "Clear Draft",
                icon="restart_alt",
                variant="outline",
                color=ThemeColor.NEGATIVE,
            )

    def on_new_draft() -> None:
        if not draft_session.has_content():
            primitives.notify("Workspace is already clean.", type="info")
            return
        reset_dialog.open()

    def on_confirm_reset() -> None:
        draft_session.reset()
        idea_area.set_value("")
        editor.set_value("")
        words_input.set_value(DEFAULT_TARGET_WORDS)
        ctx_dialog.clear_search()
        ctx_dialog.refresh()
        sync_chip()
        render_history()
        sync_status()
        sync_editor_actions()
        reset_dialog.close()
        primitives.notify("Started a new draft.", type="info")

    confirm_reset_btn.on_click(on_confirm_reset)

    def on_config_changed(new_cfg: AppConfig, changed: frozenset[str]) -> None:
        nonlocal active_db_path
        if any(w.is_deleted for w in (api_key_banner, ctx_chip)):
            return
        if "writer_llm" in changed:
            api_key_banner.set_visibility(
                not new_cfg.writer_llm.is_configured and not ctx.offline
            )
        if "drafting" in changed:
            ctx_state.sync_config(new_cfg)
            hist_state.sync_config(new_cfg)
            ctx_dialog.refresh()
        if "researcher_llm" in changed or "trends" in changed:
            ctx_dialog.sync_config()
        if "storage" in changed and new_cfg.storage.db_path != active_db_path:
            active_db_path = new_cfg.storage.db_path
            ctx_dialog.clear_search()

    tasks = TaskTracker()

    async def _sync_posts_after_change() -> None:
        if ctx_chip.is_deleted:
            return
        ids = {item.post.id for item in ctx_state.voice + ctx_state.knowledge}
        if ids:
            stored = await run_blocking(
                lambda: {pid: ctx.post_storage.get(pid) for pid in ids},
                ctx=ctx,
            )
            if ctx_chip.is_deleted:
                return
            if ctx_state.sync_stored_posts(stored):
                ctx_dialog.refresh()
        ctx_dialog.refresh_open_search()

    def on_posts_changed() -> None:
        if ctx_chip.is_deleted:
            return
        tasks.schedule(_sync_posts_after_change())

    unsubscribe_config = ctx.subscribe_config_changed(on_config_changed)
    unsubscribe_posts = ctx.subscribe_posts_changed(on_posts_changed)

    def _cleanup() -> None:
        unsubscribe_config()
        unsubscribe_posts()
        tasks.cancel_all()

    layout.on_client_delete(_cleanup)

    def _on_editor_change() -> None:
        draft_session.draft_text = editor.value or ""
        sync_status()
        sync_editor_actions()

    build_btn.on_click(on_build)
    gen_btn.on_click(on_generate)
    use_idea_btn.on_click(on_use_idea)
    save_btn.on_click(open_save_dialog)
    new_draft_btn.on_click(on_new_draft)
    editor.on_value_change(lambda _: _on_editor_change())

    sync_chip()
    sync_editor_actions()
    if hist_state.history:
        render_history()
        sync_status()
