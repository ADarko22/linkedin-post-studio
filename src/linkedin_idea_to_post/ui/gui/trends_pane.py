from __future__ import annotations

import logging
from collections.abc import Callable
from urllib.parse import urlsplit

from nicegui import ui
from nicegui.events import ValueChangeEventArguments

from linkedin_idea_to_post.app_context import AppContext
from linkedin_idea_to_post.config import ConfigurationError, freshness_label
from linkedin_idea_to_post.domain.trends import TrendItem, TrendResearchError
from linkedin_idea_to_post.ui.gui import layout, post_cards, primitives
from linkedin_idea_to_post.ui.gui.draft_context_state import (
    AUTO_TREND_AREA,
    ContextSectionSpec,
    DraftContextState,
    TrendContextItem,
    trend_area_selector_options,
)
from linkedin_idea_to_post.ui.gui.helpers import run_blocking
from linkedin_idea_to_post.ui.gui.styles import LayoutClass, Props, ThemeColor
from linkedin_idea_to_post.use_case.trends.keyword_extractor import (
    extract_trend_keywords,
    needs_keyword_extraction,
)

logger = logging.getLogger(__name__)


def _safe_http_url(raw: str) -> str:
    url = raw.strip()
    parsed = urlsplit(url)
    return url if parsed.scheme in {"http", "https"} and parsed.netloc else ""


class TrendReaderModal:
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


class TrendsPane:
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
        self._extracting = False
        self._empty_research_btn: ui.button | None = None
        self._reader = TrendReaderModal()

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

                with primitives.row(full_width=False, gap="xs", shrink=True):
                    self._clear_btn = primitives.button(
                        "Clear",
                        icon="delete_sweep",
                        variant="flat",
                        tooltip="Clear trend findings",
                        on_click=self._on_clear_trends,
                    ).classes(LayoutClass.SHRINK_0)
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

            with primitives.row(gap="xs", shrink=True, no_wrap=True):
                self._keyword_input = primitives.text_input(
                    "Add keyword or topic",
                    placeholder="e.g. coding agents, EU AI Act",
                    grow=True,
                )
                self._keyword_input.on("keydown.enter", self._commit_keyword_input)
                self._area_select = primitives.select_input(
                    trend_area_selector_options(ctx.config.trends.sources),
                    label="Area",
                    value=AUTO_TREND_AREA,
                    width="md",
                    tooltip="Auto picks matching sources, or target one area for new keywords",
                )
                self._add_keyword_btn = primitives.icon_button(
                    "add",
                    color=ThemeColor.PRIMARY,
                    tooltip="Add keyword",
                    shrink=True,
                    on_click=self._commit_keyword_input,
                )
                self._extract_btn = primitives.icon_button(
                    "auto_awesome",
                    color=ThemeColor.PRIMARY,
                    tooltip="Extract keywords from Idea",
                    shrink=True,
                    on_click=lambda: self._on_extract_keywords(manual=True),
                )

            self._chips_row = primitives.row(wrap=True, gap="xs", shrink=True)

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
        self._count_badge.set_text(self._state.section_badge_text(self._spec))

    def sync_config(self) -> None:
        if self.container.is_deleted:
            return
        self._api_key_banner.set_visibility(
            not self._ctx.config.has_researcher_api_key and not self._ctx.offline
        )
        enabled = [s.name for s in self._ctx.config.trends.sources if s.enabled]
        if enabled:
            days = self._ctx.config.trends.recency_days
            summary = f"Sources: {', '.join(enabled)} · {freshness_label(days)}"
        else:
            summary = "No trend sources enabled in Configuration."
        self._sources_lbl.set_text(summary)
        options = trend_area_selector_options(self._ctx.config.trends.sources)
        value = (
            self._area_select.value
            if self._area_select.value in options
            else AUTO_TREND_AREA
        )
        self._area_select.set_options(options, value=value)

    def render_keywords(self) -> None:
        if self._chips_row.is_deleted:
            return
        self._chips_row.clear()
        with self._chips_row:
            if not self._state.trend_keywords:
                primitives.text(
                    "No search keywords yet — type a keyword or click Extract from Idea.",
                    tone="muted",
                )
                return
            for kw in self._state.trend_keywords:

                def _on_chip_change(
                    ev: ValueChangeEventArguments[bool], target: str = kw.text
                ) -> None:
                    if not ev.value:
                        self._on_remove_keyword(target)

                label = f"{kw.text} · {kw.category}" if kw.category else kw.text
                ui.chip(
                    label,
                    removable=True,
                    color=ThemeColor.PRIMARY,
                    text_color="white",
                    on_value_change=_on_chip_change,
                ).props(Props.DENSE)

    async def ensure_prefilled_keywords(self) -> None:
        if (
            self._state.trend_keywords
            or self._state.trend_keywords_edited
            or self._extracting
        ):
            return
        await self._on_extract_keywords(manual=False)

    def render_cards(self) -> None:
        if self._cards_box.is_deleted:
            return
        self._clear_btn.set_visibility(bool(self._state.trends))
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

    def _selected_area(self) -> str:
        raw = str(self._area_select.value or "").strip()
        return "" if not raw or raw == AUTO_TREND_AREA else raw

    def _commit_keyword_input(self) -> None:
        raw = (self._keyword_input.value or "").strip()
        if not raw:
            return
        added = self._state.add_trend_keyword(raw, category=self._selected_area())
        self._keyword_input.set_value("")
        if added:
            self.render_keywords()

    def _on_clear_trends(self) -> None:
        if not self._state.trends:
            return
        self._state.clear_trends()
        ui.notify("Cleared trend findings.", type="info")
        self.render_cards()
        self._on_change()

    def _on_remove_keyword(self, keyword: str) -> None:
        self._state.remove_trend_keyword(keyword)
        self.render_keywords()

    def _apply_extracted_keywords(self, keywords: list[str], *, manual: bool) -> None:
        if not manual:
            if self._state.prefill_trend_keywords(keywords):
                self.render_keywords()
            return
        if not keywords:
            ui.notify("No keywords could be extracted from the Idea.", type="info")
            return
        added = self._state.merge_trend_keywords(keywords)
        if not added:
            ui.notify("All extracted keywords are already listed.", type="info")
            return
        ui.notify(f"Added {len(added)} keyword(s) from Idea.", type="positive")
        self.render_keywords()

    async def _on_extract_keywords(self, *, manual: bool) -> None:
        if self._extracting or self.container.is_deleted:
            return
        idea = self._get_idea().strip()
        if not idea:
            if manual:
                ui.notify("Write an idea first.", type="warning")
            return

        if not needs_keyword_extraction(idea):
            keywords = extract_trend_keywords(idea, self._ctx.embedding_generator)
            self._apply_extracted_keywords(keywords, manual=manual)
            return

        async def _extract() -> None:
            self._extracting = True
            try:
                keywords = await layout.run_with_embedding_feedback(
                    self._ctx,
                    lambda: extract_trend_keywords(idea, self._ctx.embedding_generator),
                )
            except Exception as exc:
                if not self.container.is_deleted:
                    ui.notify(f"Failed to extract keywords: {exc}", type="negative")
                return
            finally:
                self._extracting = False

            if self.container.is_deleted:
                return
            self._apply_extracted_keywords(keywords, manual=manual)

        await layout.run_with_disabled([self._extract_btn], _extract)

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
        self._commit_keyword_input()
        groups = self._state.trend_keyword_groups()
        full_query = self._state.trend_search_query()
        if not groups or not full_query:
            ui.notify(
                "Add at least one keyword or click Extract from Idea before researching.",
                type="warning",
            )
            return

        async def _research() -> None:
            self._researching = True
            try:
                self._set_empty_btn_enabled(False)
                self._set_status_visible(True)
                result = await run_blocking(
                    lambda: self._ctx.trend_research_service.research_groups(
                        groups, full_query=full_query
                    ),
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
                ui.notify(
                    "No trend findings returned for these keywords.",
                    type="info",
                )

            self.render_cards()
            self._on_change()

        await layout.run_with_disabled([self._research_btn], _research)
