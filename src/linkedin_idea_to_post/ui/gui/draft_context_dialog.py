from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from nicegui import ui

from linkedin_idea_to_post.app_context import AppContext
from linkedin_idea_to_post.config import ConfigurationError
from linkedin_idea_to_post.domain.post import Post
from linkedin_idea_to_post.domain.storage import PostGetQuery
from linkedin_idea_to_post.domain.trends import TrendItem, TrendResearchError
from linkedin_idea_to_post.ui.gui import (
    context_mode_picker,
    layout,
    post_cards,
    post_modals,
    primitives,
)
from linkedin_idea_to_post.ui.gui.draft_context_state import (
    DEFAULT_CONTEXT_SECTIONS,
    MAX_SEARCH,
    ContextItem,
    ContextModeOption,
    ContextSectionId,
    ContextSectionSpec,
    DraftContextState,
    Role,
    TrendContextItem,
    filter_search_matches,
    mode_option_for_item,
    mode_options_for_role,
    section_for_id,
    set_item_mode,
)
from linkedin_idea_to_post.ui.gui.helpers import run_blocking
from linkedin_idea_to_post.ui.gui.styles import LayoutClass, ThemeColor

_SEARCH_DEBOUNCE_SEC = 0.2
logger = logging.getLogger(__name__)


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

        self._search_open = False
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

                self._toggle_search_btn = primitives.button(
                    "Add from archive",
                    icon="add",
                    variant="outline",
                    on_click=self._toggle_search_drawer,
                ).classes(LayoutClass.SHRINK_0)

            self._search_drawer = primitives.column(gap="xs")
            self._search_drawer.classes(LayoutClass.SHRINK_0)
            self._search_drawer.set_visibility(False)
            with self._search_drawer:
                self._search_input = primitives.text_input(
                    f"Search archive (up to {MAX_SEARCH})",
                    placeholder="Keywords or #hashtags...",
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
                with ui.element("div").classes(LayoutClass.STUDIO_EMPTY_BOX):
                    primitives.icon(
                        self._spec.icon, size="28px", color=ThemeColor.MUTED
                    )
                    primitives.heading(self._spec.empty_title, level=2)
                    primitives.text(self._spec.empty_hint, tone="muted")
                    primitives.button(
                        "Add from archive",
                        icon="add",
                        variant="outline",
                        on_click=self._open_search_drawer,
                    ).classes("mt-1.5")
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
        if not self._last_query or not self._search_open:
            return
        self._render_search_results(self._last_matches)

    def sync_open_search(self) -> None:
        """Ensure an open search drawer reflects current role state and pending input."""
        if not self._search_open:
            return
        query = (self._search_input.value or "").strip()
        if not query:
            return
        if query == self._last_query:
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
        self._set_search_open(False)

    def dispose(self) -> None:
        self.cancel_pending_search()

    def _open_search_drawer(self) -> None:
        self._set_search_open(True)

    def _toggle_search_drawer(self) -> None:
        self._set_search_open(not self._search_open)

    def _set_search_open(self, opened: bool) -> None:
        self._search_open = opened
        self._search_drawer.set_visibility(opened)
        self._toggle_search_btn.set_text(
            "Close search" if opened else "Add from archive"
        )
        primitives.set_button_icon(
            self._toggle_search_btn, "close" if opened else "add"
        )
        if opened:
            self.sync_open_search()
        else:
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
        if not self._search_open:
            return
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
            if (
                self._search_box.is_deleted
                or not self._search_open
                or seq != self._search_seq
            ):
                return
            ui.notify(f"Archive search failed: {exc}", type="negative")
            return
        if (
            self._search_box.is_deleted
            or not self._search_open
            or seq != self._search_seq
        ):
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


def _safe_http_url(raw: str) -> str:
    url = raw.strip()
    parsed = urlsplit(url)
    return url if parsed.scheme in {"http", "https"} and parsed.netloc else ""


class _TrendReaderModal:
    """Compact detail modal for reading a trend finding's full summary and source link."""

    def __init__(self) -> None:
        with layout.modal_dialog("md", blur="blur(3px)") as (dialog, _):
            self._dialog = dialog
            header = layout.modal_header("Trend Finding", on_close=dialog.close)
            self._title = header.title_label
            self._meta_row = primitives.row(gap="sm", shrink=True, wrap=True)
            with primitives.scroll_box(height="sm"):
                self._summary = primitives.text("", tone="prose")
            self._url_row = primitives.row(gap="xs", shrink=True)
            self._footer = primitives.row(justify="end", shrink=True)

    def open(self, item: TrendItem) -> None:
        self._title.set_text(item.title)
        self._meta_row.clear()
        with self._meta_row:
            primitives.pill(item.source_name)
            if item.published_at:
                primitives.text(item.published_at, tone="muted", shrink=True)

        self._summary.set_text(item.summary.strip() or "No summary provided.")

        url = _safe_http_url(item.url)
        self._url_row.clear()
        self._url_row.set_visibility(bool(url))
        if url:
            with self._url_row:
                ui.link(url, url, new_tab=True).classes(
                    f"{LayoutClass.LINK} {LayoutClass.BREAK_ALL}"
                )

        self._footer.clear()
        with self._footer:
            primitives.button("Close", variant="flat", on_click=self._dialog.close)
            if url:
                open_btn = primitives.button(
                    "Open Source",
                    icon="open_in_new",
                    variant="primary",
                )
                open_btn.props["href"] = url
                open_btn.props["target"] = "_blank"
                open_btn.props["rel"] = "noopener noreferrer"

        self._dialog.open()


class _TrendsPane:
    """Section pane for researching and curating live web trend findings."""

    def __init__(
        self,
        ctx: AppContext,
        state: DraftContextState,
        spec: ContextSectionSpec,
        *,
        get_idea: Callable[[], str],
        on_change: Callable[[], None],
        on_open_settings: Callable[[], None] | None = None,
    ) -> None:
        self._ctx = ctx
        self._state = state
        self._spec = spec
        self._get_idea = get_idea
        self._on_change = on_change
        self._researching = False
        self._empty_research_btn: ui.button | None = None
        self._reader = _TrendReaderModal()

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

                self._research_btn = primitives.button(
                    "Research",
                    icon="travel_explore",
                    variant="primary",
                    on_click=self._on_research,
                ).classes(LayoutClass.SHRINK_0)

            self._api_key_banner, _ = layout.warning_banner(
                "No AI Researcher API key configured. Add your key in Configuration to run trend research."
            )
            if on_open_settings is not None:
                with self._api_key_banner:
                    primitives.button(
                        "Configure API Key",
                        icon="settings",
                        variant="outline",
                        size="sm",
                        on_click=on_open_settings,
                    ).classes(LayoutClass.SHRINK_0)

            self._sources_lbl = primitives.text("", tone="muted", shrink=True)
            self._status_row = primitives.row(gap="xs", shrink=True)
            self._status_row.set_visibility(False)
            with self._status_row:
                ui.spinner(size="sm", color=ThemeColor.PRIMARY)
                primitives.text(
                    "Researching trends across active sources...",
                    tone="muted",
                )
            self._cards_box = ui.element("div").classes(LayoutClass.STUDIO_LIST_SCROLL)

        self.sync_config()

    def set_visible(self, visible: bool) -> None:
        self.container.set_visibility(visible)

    def sync_badge(self) -> None:
        _sync_section_badge(self._count_badge, self._state, self._spec)

    def sync_config(self) -> None:
        if self.container.is_deleted:
            return
        self._api_key_banner.set_visibility(
            not self._ctx.config.has_researcher_api_key and not self._ctx.offline
        )
        enabled = [s.name for s in self._ctx.config.trends.sources if s.enabled]
        if enabled:
            days = self._ctx.config.trends.recency_days
            summary = f"Sources: {', '.join(enabled)} · Last {days}d"
        else:
            summary = "No trend sources enabled in Configuration."
        self._sources_lbl.set_text(summary)

    def render_cards(self) -> None:
        self._cards_box.clear()
        self._empty_research_btn = None
        with self._cards_box:
            if not self._state.trends:
                with ui.element("div").classes(LayoutClass.STUDIO_EMPTY_BOX):
                    primitives.icon(
                        self._spec.icon, size="28px", color=ThemeColor.MUTED
                    )
                    primitives.heading(self._spec.empty_title, level=2)
                    primitives.text(self._spec.empty_hint, tone="muted")
                    empty_btn = primitives.button(
                        "Research",
                        icon="travel_explore",
                        variant="outline",
                        on_click=self._on_research,
                    ).classes("mt-1.5")
                    if self._researching:
                        empty_btn.disable()
                    self._empty_research_btn = empty_btn
                return

            for entry in self._state.trends:
                self._render_trend_card(entry)

    def _render_trend_card(self, entry: TrendContextItem) -> None:
        item = entry.item
        card = layout.panel_card(size="compact")
        post_cards.set_card_muted(card, not entry.selected)
        url = _safe_http_url(item.url)

        with card:
            with primitives.row(
                justify="between", align="start", no_wrap=True, gap="sm"
            ):
                cb = primitives.checkbox(value=entry.selected, compact=True)
                cb.on_value_change(
                    lambda ev, t=entry, c=card: self._on_toggle(t, bool(ev.value), c)
                )

                title_lbl = ui.label(item.title).classes(
                    f"{LayoutClass.TEXT_BODY} {LayoutClass.GROW_FLEX} "
                    f"{LayoutClass.CLICKABLE_PRIMARY} font-medium leading-snug"
                )
                title_lbl.on("click", lambda _, it=item: self._reader.open(it))

                with primitives.row(
                    full_width=False, shrink=True, gap="xs", no_wrap=True
                ):
                    primitives.pill(item.source_name)
                    if item.published_at:
                        primitives.text(item.published_at, tone="muted", shrink=True)
                    if url:
                        with ui.link("", url, new_tab=True).classes(
                            "inline-flex items-center no-underline"
                        ):
                            primitives.icon(
                                "open_in_new",
                                size="18px",
                                color=ThemeColor.PRIMARY,
                            ).tooltip("Open source")
                    primitives.icon_button(
                        "delete",
                        color=ThemeColor.NEGATIVE,
                        tooltip="Remove",
                        shrink=True,
                        on_click=lambda _, t=entry: self._on_remove(t),
                    )

            summary = item.summary.strip()
            if summary:
                with ui.element("div").classes(LayoutClass.CARD_FOOTER_INDENT):
                    summary_lbl = primitives.text(summary, tone="muted")
                    summary_lbl.classes(LayoutClass.CURSOR_POINTER)
                    summary_lbl.on("click", lambda _, it=item: self._reader.open(it))

    def _on_toggle(
        self, target: TrendContextItem, checked: bool, card: ui.card
    ) -> None:
        self._state.toggle_trend(target, checked)
        if not card.is_deleted:
            post_cards.set_card_muted(card, not checked)
        self._on_change()

    def _on_remove(self, target: TrendContextItem) -> None:
        self._state.remove_trend(target)
        self.render_cards()
        self._on_change()

    def _set_empty_btn_enabled(self, enabled: bool) -> None:
        if (
            self._empty_research_btn is not None
            and not self._empty_research_btn.is_deleted
        ):
            self._empty_research_btn.set_enabled(enabled)

    def _set_status_visible(self, visible: bool) -> None:
        if not self._status_row.is_deleted:
            self._status_row.set_visibility(visible)

    async def _on_research(self) -> None:
        if self._researching:
            return
        idea = self._get_idea().strip()
        if not idea:
            ui.notify("Write an idea first.", type="warning")
            return

        async def _research() -> None:
            self._researching = True
            try:
                self._set_empty_btn_enabled(False)
                self._set_status_visible(True)
                result = await run_blocking(
                    lambda: self._ctx.trend_research_service.research(idea),
                    ctx=self._ctx,
                )
            except ConfigurationError as exc:
                if self.container.is_deleted:
                    return
                message = f"{exc} {exc.hint}" if exc.hint else str(exc)
                ui.notify(message, type="warning", close_button=True, timeout=8000)
                return
            except TrendResearchError as exc:
                if self.container.is_deleted:
                    return
                message = str(exc) or "Trend research failed. Please try again."
                ui.notify(message, type="negative", close_button=True, timeout=8000)
                return
            except Exception:
                logger.exception("Unexpected trend research failure")
                if self.container.is_deleted:
                    return
                ui.notify("Trend research failed. Please try again.", type="negative")
                return
            finally:
                self._researching = False
                self._set_empty_btn_enabled(True)
                self._set_status_visible(False)

            if self.container.is_deleted:
                return

            self._state.merge_trend_results(result.items)
            # Notify before clearing _cards_box, which may hold the clicked empty-state button.
            for warning in result.warnings:
                ui.notify(warning, type="warning", close_button=True, timeout=8000)
            if result.items:
                ui.notify(
                    f"Found {len(result.items)} trend finding(s). Check items to include in your draft.",
                    type="positive",
                )
            else:
                ui.notify("No trend findings returned for this idea.", type="info")

            self.render_cards()
            self._on_change()

        await layout.run_with_disabled([self._research_btn], _research)


class DraftContextDialog:
    """Multi-section Context Studio modal for curating Voice, Knowledge, and Trends."""

    def __init__(
        self,
        ctx: AppContext,
        state: DraftContextState,
        *,
        get_idea: Callable[[], str],
        on_change: Callable[[], None],
        on_open_settings: Callable[[], None] | None = None,
    ) -> None:
        self._ctx = ctx
        self._state = state
        self._get_idea = get_idea
        self._on_change = on_change
        self._on_open_settings = on_open_settings
        self._nav_entries: dict[ContextSectionId, _NavEntry] = {}
        self._archive_panes: dict[Role, _ArchiveRolePane] = {}
        self._trends_pane: _TrendsPane | None = None
        self._panes: dict[ContextSectionId, _ArchiveRolePane | _TrendsPane] = {}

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
        self._dialog.open()

    def clear_search(self) -> None:
        for pane in self._archive_panes.values():
            pane.clear_search()

    def refresh(self) -> None:
        for pane in self._archive_panes.values():
            pane.render_cards()
            pane.refresh_search_results()
        if self._trends_pane is not None:
            self._trends_pane.render_cards()
        self._sync_badges()

    def sync_config(self) -> None:
        if self._trends_pane is not None:
            self._trends_pane.sync_config()

    def _open_settings(self) -> None:
        self._dialog.close()
        if self._on_open_settings is not None:
            self._on_open_settings()

    def _cancel_pending_searches(self) -> None:
        for pane in self._archive_panes.values():
            pane.cancel_pending_search()

    def _dispose(self) -> None:
        for pane in self._archive_panes.values():
            pane.dispose()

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
                )
                self._archive_panes[spec.role] = archive_pane
                self._panes[spec.id] = archive_pane
            else:
                trends_pane = _TrendsPane(
                    self._ctx,
                    self._state,
                    spec,
                    get_idea=self._get_idea,
                    on_change=self._sync_badges,
                    on_open_settings=open_settings,
                )
                self._trends_pane = trends_pane
                self._panes[spec.id] = trends_pane

    def _select_section(self, section_id: ContextSectionId) -> None:
        self._state.select_section(section_id)
        self._sync_active_section()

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
            ui.notify(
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
        ui.notify(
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
