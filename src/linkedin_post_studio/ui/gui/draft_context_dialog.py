from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from nicegui import ui

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.domain.post import Post
from linkedin_post_studio.domain.storage import PostGetQuery
from linkedin_post_studio.ui.gui import (
    context_mode_picker,
    layout,
    post_cards,
    post_modals,
    primitives,
)
from linkedin_post_studio.ui.gui.draft_context_state import (
    DEFAULT_CONTEXT_SECTIONS,
    MAX_SEARCH,
    ContextItem,
    ContextModeOption,
    ContextSectionId,
    ContextSectionSpec,
    DraftContextState,
    Role,
    filter_search_matches,
    mode_option_for_item,
    mode_options_for_role,
    section_for_id,
    set_item_mode,
)
from linkedin_post_studio.ui.gui.draft_history_state import DEFAULT_TARGET_WORDS
from linkedin_post_studio.ui.gui.helpers import run_blocking
from linkedin_post_studio.ui.gui.styles import LayoutClass, ThemeColor
from linkedin_post_studio.ui.gui.trends_pane import TrendsPane

_SEARCH_DEBOUNCE_SEC = 0.2


@dataclass(frozen=True)
class _NavEntry:
    spec: ContextSectionSpec
    button: ui.element
    badge: ui.badge


def _sync_section_badge(
    badge: ui.badge, state: DraftContextState, spec: ContextSectionSpec
) -> None:
    badge.set_text(state.section_badge_text(spec))
    primitives.set_badge_color(
        badge,
        ThemeColor.WARNING
        if state.is_section_at_limit(spec)
        else ThemeColor.NEUTRAL_BADGE,
    )


class _ArchiveRolePane:
    """Section pane for an archive-backed role (Voice or Knowledge)."""

    def __init__(
        self,
        ctx: AppContext,
        state: DraftContextState,
        spec: ContextSectionSpec,
        *,
        on_toggle_item: Callable[[ContextItem, bool, ui.checkbox], None],
        on_remove_item: Callable[[ContextItem], None],
        on_add_manual: Callable[[Post, Role], None],
        on_preview_context: Callable[[Post], None],
        on_preview_search: Callable[[Post, Role], None],
        on_extract_from_idea: Callable[[Role, ui.button], Awaitable[None]],
    ) -> None:
        if spec.role is None:
            raise ValueError(f"Archive pane requires a role: {spec.id!r}")
        self._ctx = ctx
        self._state = state
        self._spec = spec
        self._role: Role = spec.role
        self._on_toggle_item = on_toggle_item
        self._on_remove_item = on_remove_item
        self._on_add_manual = on_add_manual
        self._on_preview_context = on_preview_context
        self._on_preview_search = on_preview_search
        self._on_extract_from_idea = on_extract_from_idea

        self._syncing_search = False
        self._search_seq = 0
        self._search_timer: ui.timer | None = None
        self._last_matches: list[Post] = []
        self._last_query = ""

        self.container = ui.element("div").classes(LayoutClass.STUDIO_ROLE_PANE)
        with self.container:
            with primitives.row(justify="between", align="start", shrink=True):
                with primitives.column(gap="xs", full_width=False, grow=True):
                    with primitives.row(full_width=False, gap="sm", shrink=True):
                        primitives.heading(spec.label, level=1)
                        self._count_badge = primitives.badge(
                            state.section_badge_text(spec),
                            color=ThemeColor.NEUTRAL_BADGE,
                            shrink=True,
                        )
                    primitives.text(spec.subtitle, tone="muted")

                extract_btn = primitives.button(
                    "Extract from Idea",
                    icon="auto_awesome",
                    variant="outline",
                    size="sm",
                    tooltip=f"Suggest {spec.label} candidates from your current Idea",
                ).classes(LayoutClass.SHRINK_0)
                extract_btn.on_click(
                    lambda: self._on_extract_from_idea(self._role, extract_btn)
                )

            # Single always-available inline search replaces separate drawer/empty-state add triggers.
            with primitives.column(gap="xs").classes(LayoutClass.SHRINK_0):
                self._search_input = primitives.text_input(
                    f"Add from archive (up to {MAX_SEARCH})",
                    placeholder="Search posts by keyword or #hashtag...",
                    clearable=True,
                )
                self._search_panel, self._search_info, self._search_box = (
                    layout.search_results_panel()
                )

            self._cards_box = ui.element("div").classes(LayoutClass.STUDIO_LIST_SCROLL)

        self._search_input.on_value_change(self._on_search_changed)

    def set_visible(self, visible: bool) -> None:
        self.container.set_visibility(visible)

    def sync_badge(self) -> None:
        _sync_section_badge(self._count_badge, self._state, self._spec)

    def render_cards(self) -> None:
        items = self._state.items_for(self._role)
        self._cards_box.clear()
        with self._cards_box:
            if not items:
                layout.studio_empty_state(
                    self._spec.icon, self._spec.empty_title, self._spec.empty_hint
                )
                return

            options = mode_options_for_role(self._role)
            picker_tooltip = (
                "Choose how this example shapes the draft's style"
                if self._role == "voice"
                else "Choose how the draft should relate to this post"
            )
            for item in items:
                manual = item.source == "manual"

                def _toggle(
                    checked: bool, cb: ui.checkbox, target: ContextItem = item
                ) -> None:
                    self._on_toggle_item(target, checked, cb)

                def _trailing(target: ContextItem = item) -> None:
                    primitives.icon_button(
                        "delete",
                        color=ThemeColor.NEGATIVE,
                        tooltip="Remove",
                        shrink=True,
                        on_click=lambda _, t=target: self._on_remove_item(t),
                    )

                def _footer(
                    target: ContextItem = item,
                    opts: tuple[ContextModeOption, ...] = options,
                    tip: str = picker_tooltip,
                ) -> None:
                    def _on_mode_select(chosen: ContextModeOption) -> None:
                        set_item_mode(target, chosen.value)

                    context_mode_picker.render_context_mode_picker(
                        opts,
                        mode_option_for_item(target),
                        on_select=_on_mode_select,
                        tooltip=tip,
                    )

                post_cards.context_post_card(
                    item.post,
                    selected=item.selected,
                    on_toggle=_toggle,
                    on_preview=self._on_preview_context,
                    badge_text="Added" if manual else "Suggested",
                    accent="manual" if manual else "suggested",
                    trailing_controls=_trailing,
                    footer_controls=_footer,
                )

    def refresh_search_results(self) -> None:
        if not self._last_query:
            return
        self._render_search_results(self._last_matches)

    def sync_open_search(self, *, force: bool = False) -> None:
        """Ensure any active search query reflects current role state."""
        query = (self._search_input.value or "").strip()
        if not query:
            return
        if not force and query == self._last_query:
            self._render_search_results(self._last_matches)
            return
        self._cancel_search_timer()
        self._search_timer = ui.timer(0, self._run_search, once=True)

    def cancel_pending_search(self) -> None:
        """Abort any queued debounce timer or in-flight search query."""
        self._cancel_search_timer()
        self._search_seq += 1

    def clear_search(self) -> None:
        self.cancel_pending_search()
        self._last_matches = []
        self._last_query = ""
        self._syncing_search = True
        try:
            self._search_input.set_value("")
        finally:
            self._syncing_search = False
        self._search_box.clear()
        self._search_info.set_text("")
        self._search_panel.set_visibility(False)

    def dispose(self) -> None:
        self.cancel_pending_search()

    def _cancel_search_timer(self) -> None:
        if self._search_timer is not None:
            self._search_timer.cancel()
            self._search_timer = None

    def _on_search_changed(self) -> None:
        if self._syncing_search:
            return
        self._cancel_search_timer()
        query = (self._search_input.value or "").strip()
        if not query:
            self._search_seq += 1
            self._last_matches = []
            self._last_query = ""
            self._search_panel.set_visibility(False)
            self._search_box.clear()
            return
        self._search_timer = ui.timer(_SEARCH_DEBOUNCE_SEC, self._run_search, once=True)

    async def _run_search(self) -> None:
        self._search_timer = None
        query = (self._search_input.value or "").strip()
        if not query:
            return
        self._search_seq += 1
        seq = self._search_seq
        try:
            posts = await run_blocking(
                lambda: self._ctx.post_storage.get_all(
                    PostGetQuery(
                        limit=self._ctx.config.storage.post_get_all_page_size,
                        page=1,
                    )
                ),
                ctx=self._ctx,
            )
        except Exception as exc:
            if self._search_box.is_deleted or seq != self._search_seq:
                return
            primitives.notify(f"Archive search failed: {exc}", type="negative")
            return
        if self._search_box.is_deleted or seq != self._search_seq:
            return
        self._last_query = query
        self._last_matches = filter_search_matches(posts, query)
        self._render_search_results(self._last_matches)

    def _render_search_results(self, matches: list[Post]) -> None:
        self._search_box.clear()
        self._search_panel.set_visibility(True)
        self._search_info.set_text(
            f"{len(matches)} result(s) (max {MAX_SEARCH}) — click preview to inspect"
            if matches
            else "No matching posts."
        )
        with self._search_box:
            for post in matches:
                post_cards.search_result_card(
                    post,
                    on_preview=lambda p: self._on_preview_search(p, self._role),
                    action_label=f"Add to {self._spec.label}",
                    on_add=lambda p: self._on_add_manual(p, self._role),
                    already_added=self._state.has_post_in_role(post.id, self._role),
                )


class DraftContextDialog:
    """Multi-section Context Studio modal for curating Voice, Knowledge, and Trends."""

    def __init__(
        self,
        ctx: AppContext,
        state: DraftContextState,
        *,
        get_idea: Callable[[], str],
        on_change: Callable[[], None],
        get_target_word_count: Callable[[], int] | None = None,
        on_open_settings: Callable[[], None] | None = None,
        on_activity: layout.ActivityCallback | None = None,
    ) -> None:
        self._ctx = ctx
        self._state = state
        self._get_idea = get_idea
        self._get_target_word_count = get_target_word_count
        self._on_change = on_change
        self._on_open_settings = on_open_settings
        self._on_activity = on_activity
        self._nav_entries: dict[ContextSectionId, _NavEntry] = {}
        self._archive_panes: dict[Role, _ArchiveRolePane] = {}
        self._trends_pane: TrendsPane | None = None
        self._panes: dict[ContextSectionId, _ArchiveRolePane | TrendsPane] = {}
        self._prefill_timer: ui.timer | None = None

        self._reader = post_modals.PostReaderModal(
            title="Post Content",
            size="md",
            blur="blur(3px)",
            body_height="sm",
        )

        with layout.modal_dialog(size="studio") as (dialog, _):
            self._dialog = dialog
            with ui.element("div").classes(LayoutClass.STUDIO_HEADER):
                header = layout.modal_header(
                    "Draft Context",
                    on_close=dialog.close,
                    icon="tune",
                )
                with header.actions_row:
                    primitives.button(
                        "Done",
                        icon="check",
                        variant="positive",
                        on_click=dialog.close,
                    )

            with ui.element("div").classes(LayoutClass.STUDIO_BODY):
                with (
                    ui.element("nav")
                    .props('aria-label="Context sections" role=tablist')
                    .classes(LayoutClass.STUDIO_RAIL)
                ):
                    self._build_nav_rail()
                with ui.element("div").classes(LayoutClass.STUDIO_PANE):
                    self._build_panes()

        self._dialog.on("hide", self._cancel_pending_searches)
        layout.on_client_delete(self._dispose)
        self._sync_active_section()
        self.refresh()

    def open(self, *, focus_actionable: bool = False) -> None:
        if focus_actionable:
            self._state.ensure_actionable_section()
            self._sync_active_section()
        for pane in self._archive_panes.values():
            pane.sync_open_search()
        if self._trends_pane is not None:
            self._trends_pane.sync_on_open()
        if self._state.active_section == "trends":
            self._schedule_trends_prefill()
        self._dialog.open()

    def clear_search(self) -> None:
        for pane in self._archive_panes.values():
            pane.clear_search()

    def refresh_open_search(self) -> None:
        for pane in self._archive_panes.values():
            pane.sync_open_search(force=True)

    def refresh(self) -> None:
        for pane in self._archive_panes.values():
            pane.render_cards()
            pane.refresh_search_results()
        if self._trends_pane is not None:
            self._trends_pane.sync_on_open()
        self._sync_badges()

    def sync_config(self) -> None:
        if self._trends_pane is not None:
            self._trends_pane.sync_config()

    def _open_settings(self) -> None:
        self._dialog.close()
        if self._on_open_settings is not None:
            self._on_open_settings()

    def _cancel_prefill_timer(self) -> None:
        if self._prefill_timer is not None:
            self._prefill_timer.cancel()
            self._prefill_timer = None

    def _cancel_pending_searches(self) -> None:
        self._cancel_prefill_timer()
        for pane in self._archive_panes.values():
            pane.cancel_pending_search()

    def _dispose(self) -> None:
        self._cancel_prefill_timer()
        for pane in self._archive_panes.values():
            pane.dispose()

    def _schedule_trends_prefill(self) -> None:
        if (
            self._trends_pane is None
            or self._state.trend_keywords
            or self._state.trend_keywords_edited
        ):
            return
        self._cancel_prefill_timer()
        self._prefill_timer = ui.timer(
            0, self._trends_pane.ensure_prefilled_keywords, once=True
        )

    def _build_nav_rail(self) -> None:
        for spec in DEFAULT_CONTEXT_SECTIONS:
            btn = (
                ui.element("button")
                .props("type=button role=tab")
                .classes(LayoutClass.STUDIO_NAV_ITEM)
            )
            with btn:
                with primitives.row(full_width=False, gap="sm", no_wrap=True):
                    primitives.icon(spec.icon, size="18px", color=ThemeColor.PRIMARY)
                    ui.label(spec.label).classes("whitespace-nowrap")
                badge = primitives.badge(
                    self._state.section_badge_text(spec),
                    color=ThemeColor.NEUTRAL_BADGE,
                    shrink=True,
                )
            btn.on("click", lambda _, sid=spec.id: self._select_section(sid))
            self._nav_entries[spec.id] = _NavEntry(spec=spec, button=btn, badge=badge)

    def _build_panes(self) -> None:
        open_settings = (
            self._open_settings if self._on_open_settings is not None else None
        )
        for spec in DEFAULT_CONTEXT_SECTIONS:
            if spec.kind == "archive_role" and spec.role is not None:
                archive_pane = _ArchiveRolePane(
                    self._ctx,
                    self._state,
                    spec,
                    on_toggle_item=self._on_toggle_item,
                    on_remove_item=self._on_remove_item,
                    on_add_manual=self._add_manual,
                    on_preview_context=self._open_context_reader,
                    on_preview_search=self._open_search_reader,
                    on_extract_from_idea=self._extract_role_from_idea,
                )
                self._archive_panes[spec.role] = archive_pane
                self._panes[spec.id] = archive_pane
            else:
                trends_pane = TrendsPane(
                    self._ctx,
                    self._state,
                    spec,
                    get_idea=self._get_idea,
                    on_change=self._sync_badges,
                    on_open_settings=open_settings,
                    on_activity=self._on_activity,
                )
                self._trends_pane = trends_pane
                self._panes[spec.id] = trends_pane

    async def _extract_role_from_idea(self, role: Role, btn: ui.button) -> None:
        pane = self._archive_panes[role]
        if pane.container.is_deleted:
            return
        idea = self._get_idea().strip()
        if not idea:
            with pane.container:
                primitives.notify("Write an idea first.", type="warning")
            return
        target_words = (
            self._get_target_word_count()
            if self._get_target_word_count is not None
            else DEFAULT_TARGET_WORDS
        )
        section_label = section_for_id(role).label

        async def _run() -> None:
            try:
                draft_ctx = await layout.run_with_embedding_feedback(
                    self._ctx,
                    lambda: self._ctx.draft_context_service.create_context(
                        idea=idea,
                        target_word_count=target_words,
                    ),
                )
            except Exception as exc:
                if not pane.container.is_deleted:
                    with pane.container:
                        primitives.notify(
                            f"Failed to extract {section_label} candidates: {exc}",
                            type="negative",
                        )
                return
            if pane.container.is_deleted:
                return
            added = self._state.merge_auto(draft_ctx, roles=(role,))
            with pane.container:
                if added > 0:
                    primitives.notify(
                        f"Added {added} {section_label} candidate(s) from Idea.",
                        type="positive",
                    )
                else:
                    primitives.notify(
                        f"No new {section_label} candidates found for this Idea.",
                        type="info",
                    )
                pane.render_cards()
                pane.refresh_search_results()
                self._sync_badges()

        await layout.run_with_disabled([btn], _run)

    def _select_section(self, section_id: ContextSectionId) -> None:
        self._state.select_section(section_id)
        self._sync_active_section()
        if section_id == "trends":
            self._schedule_trends_prefill()

    def _sync_active_section(self) -> None:
        active = self._state.active_section
        for sid, entry in self._nav_entries.items():
            is_active = sid == active
            if is_active:
                entry.button.classes(add=LayoutClass.STUDIO_NAV_ACTIVE)
            else:
                entry.button.classes(remove=LayoutClass.STUDIO_NAV_ACTIVE)
            entry.button.props(f"aria-selected={'true' if is_active else 'false'}")
        for sid, pane in self._panes.items():
            pane.set_visible(sid == active)

    def _sync_badges(self) -> None:
        for entry in self._nav_entries.values():
            _sync_section_badge(entry.badge, self._state, entry.spec)
        for pane in self._panes.values():
            pane.sync_badge()
        self._on_change()

    def _on_toggle_item(
        self, item: ContextItem, checked: bool, cb: ui.checkbox
    ) -> None:
        if not self._state.toggle_selection(item, checked):
            primitives.notify(
                f"Limit: max {self._state.limit_for(item.role)} {item.role}.",
                type="warning",
            )
            cb.set_value(False)
            return
        self._sync_badges()

    def _on_remove_item(self, item: ContextItem) -> None:
        self._state.remove_item(item)
        pane = self._archive_panes[item.role]
        pane.render_cards()
        pane.refresh_search_results()
        self._sync_badges()

    def _add_manual(self, post: Post, role: Role) -> None:
        selected = self._state.add_manual(post, role)
        # Notify before clearing search/card containers that may hold the clicked control.
        primitives.notify(
            f"Added to {section_for_id(role).label}"
            + ("" if selected else " (unchecked: limit reached)"),
            type="positive" if selected else "warning",
        )
        pane = self._archive_panes[role]
        pane.render_cards()
        pane.refresh_search_results()
        self._sync_badges()

    def _add_and_close_reader(self, post: Post, role: Role) -> None:
        self._add_manual(post, role)
        self._reader.close()

    def _open_context_reader(self, post: Post) -> None:
        def _render_footer(_: Post) -> None:
            primitives.button("Close", variant="flat", on_click=self._reader.close)

        self._reader.open(post, render_footer=_render_footer)

    def _open_search_reader(self, post: Post, role: Role) -> None:
        section = section_for_id(role)

        def _render_footer(target: Post) -> None:
            primitives.button("Close", variant="flat", on_click=self._reader.close)
            if self._state.has_post_in_role(target.id, role):
                primitives.pill(f"Added to {section.label}", tone="ready")
            else:
                primitives.button(
                    f"Add to {section.label}",
                    icon="add",
                    variant="primary",
                    on_click=lambda _, p=target, r=role: self._add_and_close_reader(
                        p, r
                    ),
                )

        self._reader.open(post, render_footer=_render_footer)
