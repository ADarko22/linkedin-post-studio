from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from nicegui import ui

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.config import ConfigurationError
from linkedin_post_studio.domain.trends import TrendItem, TrendResearchError
from linkedin_post_studio.ui.gui import layout, post_cards, primitives
from linkedin_post_studio.ui.gui.config_state import trend_freshness_options
from linkedin_post_studio.ui.gui.draft_context_state import (
    AUTO_TREND_AREA,
    ContextSectionSpec,
    DraftContextState,
    TrendContextItem,
    TrendKeyword,
    trend_area_selector_options,
)
from linkedin_post_studio.ui.gui.formatting import format_trend_date
from linkedin_post_studio.ui.gui.helpers import run_blocking
from linkedin_post_studio.ui.gui.styles import (
    LayoutClass,
    Props,
    ThemeColor,
    area_color_class,
)
from linkedin_post_studio.use_case.trends.keyword_extractor import (
    extract_trend_keywords,
    needs_keyword_extraction,
)

logger = logging.getLogger(__name__)


def _safe_http_url(raw: str) -> str:
    url = raw.strip()
    parsed = urlsplit(url)
    return url if parsed.scheme in {"http", "https"} and parsed.netloc else ""


def _set_trend_card_selected(card: ui.card, selected: bool) -> None:
    post_cards.set_card_muted(card, not selected)
    if selected:
        card.classes(add=LayoutClass.TREND_CARD_SELECTED)
    else:
        card.classes(remove=LayoutClass.TREND_CARD_SELECTED)


def _render_trend_meta_pills(area: str, source_badge: str, date_str: str) -> bool:
    """Render area pill, source badge (if distinct from area), and date; return whether any rendered."""
    show_source = bool(source_badge and source_badge.casefold() != area.casefold())
    if not (area or show_source or date_str):
        return False
    if area:
        ui.label(area).classes(f"{LayoutClass.AREA_PILL} {area_color_class(area)}")
    if show_source:
        primitives.pill(source_badge)
    if date_str:
        primitives.text(date_str, tone="muted", shrink=True)
    return True


class TrendReaderModal:
    """Rich detail modal for reading a synthesized trend brief and its backing sources."""

    def __init__(self) -> None:
        with layout.modal_dialog("lg", blur="blur(3px)") as (dialog, _):
            self._dialog = dialog
            self._current_item: TrendItem | None = None
            header = layout.modal_header("Trend Brief", on_close=dialog.close)
            with header.actions_row:
                primitives.icon_button(
                    "content_copy",
                    tooltip="Copy brief to clipboard",
                    on_click=self._copy_brief,
                )
            self._title = header.title_label
            self._meta_row = primitives.row(gap="sm", shrink=True, wrap=True)
            with primitives.scroll_box(height="xl"):
                self._body = primitives.column(gap="lg")
            self._footer = primitives.row(justify="end", shrink=True)

    def _copy_brief(self) -> None:
        item = self._current_item
        if item is None:
            primitives.copy_to_clipboard("")
            return
        parts = [item.title]
        if item.summary.strip():
            parts.append(item.summary.strip())
        if item.details.strip() and item.details.strip() != item.summary.strip():
            parts.append(item.details.strip())
        if takeaways := [pt.strip() for pt in item.key_takeaways if pt.strip()]:
            parts.append("\n".join(f"• {pt}" for pt in takeaways))
        if item.linkedin_angle.strip():
            parts.append(f"LinkedIn angle: {item.linkedin_angle.strip()}")
        if url := _safe_http_url(item.url):
            parts.append(url)
        primitives.copy_to_clipboard("\n\n".join(parts))

    def open(self, item: TrendItem) -> None:
        self._current_item = item
        self._title.set_text(item.title)
        self._meta_row.clear()
        with self._meta_row:
            has_meta = _render_trend_meta_pills(
                item.category.strip(),
                item.source_name.strip(),
                format_trend_date(item.published_at),
            )
        self._meta_row.set_visibility(has_meta)

        self._body.clear()
        with self._body:
            self._render_body(item)

        url = _safe_http_url(item.url)
        self._footer.clear()
        with self._footer:
            primitives.button("Close", variant="flat", on_click=self._dialog.close)
            if url:
                with ui.link("", url, new_tab=True).classes("no-underline"):
                    primitives.button(
                        "Open Primary Source",
                        icon="open_in_new",
                        variant="primary",
                    )

        self._dialog.open()

    def _render_body(self, item: TrendItem) -> None:
        summary = item.summary.strip()
        details = item.details.strip()
        if summary or details:
            with primitives.column(gap="sm"):
                with primitives.row(full_width=False, gap="xs", shrink=True):
                    primitives.icon(
                        "trending_up", size="16px", color=ThemeColor.PRIMARY
                    )
                    ui.label("TREND ANALYSIS").classes(LayoutClass.FILTER_SECTION_LABEL)
                if summary:
                    ui.label(summary).classes(LayoutClass.BRIEF_LEAD)
                if details and details != summary:
                    primitives.text(details, tone="prose")
        else:
            primitives.text("No analysis provided.", tone="muted")

        takeaways = [pt.strip() for pt in item.key_takeaways if pt.strip()]
        if takeaways:
            with ui.element("div").classes(LayoutClass.BRIEF_TAKEAWAYS):
                with primitives.row(full_width=False, gap="xs", shrink=True):
                    primitives.icon(
                        "fact_check", size="16px", color=ThemeColor.POSITIVE
                    )
                    ui.label("KEY TAKEAWAYS").classes(LayoutClass.FILTER_SECTION_LABEL)
                for point in takeaways:
                    with primitives.row(align="start", gap="sm", no_wrap=True):
                        primitives.icon(
                            "check_circle_outline",
                            size="15px",
                            color=ThemeColor.POSITIVE,
                        ).classes("mt-0.5 shrink-0")
                        primitives.text(point, tone="body").classes(
                            LayoutClass.GROW_FLEX
                        )

        if angle := item.linkedin_angle.strip():
            with ui.element("div").classes(LayoutClass.ANGLE_BOX):
                with primitives.row(full_width=False, gap="xs", shrink=True):
                    primitives.icon("lightbulb", size="16px", color=ThemeColor.WARNING)
                    ui.label("LINKEDIN ANGLE").classes(LayoutClass.FILTER_SECTION_LABEL)
                ui.label(angle).classes(LayoutClass.BRIEF_LEAD)

        evidence_links = [
            (ev, ev_url) for ev in item.evidence if (ev_url := _safe_http_url(ev.url))
        ]
        primary_url = _safe_http_url(item.url)
        if evidence_links:
            with primitives.column(gap="xs"):
                with primitives.row(full_width=False, gap="xs", shrink=True):
                    primitives.icon("link", size="16px", color=ThemeColor.PRIMARY)
                    ui.label(f"BACKING SOURCES ({len(evidence_links)})").classes(
                        LayoutClass.FILTER_SECTION_LABEL
                    )
                for ev, ev_url in evidence_links:
                    with (
                        ui.element("div").classes(LayoutClass.BRIEF_SOURCE_ROW),
                        primitives.row(
                            justify="between", align="center", gap="sm", wrap=True
                        ),
                    ):
                        with primitives.row(
                            full_width=False, gap="xs", no_wrap=True
                        ).classes(LayoutClass.GROW_FLEX):
                            primitives.icon(
                                "open_in_new", size="14px", color=ThemeColor.PRIMARY
                            ).classes("shrink-0")
                            ui.link(
                                ev.title.strip() or ev_url, ev_url, new_tab=True
                            ).classes(f"{LayoutClass.LINK} {LayoutClass.GROW_FLEX}")
                        with primitives.row(
                            full_width=False, gap="xs", shrink=True, no_wrap=True
                        ):
                            if ev.source_name.strip():
                                primitives.pill(ev.source_name.strip())
                            if ev_date := format_trend_date(ev.published_at):
                                primitives.text(ev_date, tone="muted", shrink=True)
        elif primary_url:
            with primitives.column(gap="xs"):
                with primitives.row(full_width=False, gap="xs", shrink=True):
                    primitives.icon("link", size="16px", color=ThemeColor.PRIMARY)
                    ui.label("SOURCE").classes(LayoutClass.FILTER_SECTION_LABEL)
                with ui.element("div").classes(LayoutClass.BRIEF_SOURCE_ROW):
                    ui.link(primary_url, primary_url, new_tab=True).classes(
                        f"{LayoutClass.LINK} {LayoutClass.BREAK_ALL}"
                    )


class TrendsPane:
    """Section pane for researching and curating synthesized web trend briefs."""

    def __init__(
        self,
        ctx: AppContext,
        state: DraftContextState,
        spec: ContextSectionSpec,
        *,
        get_idea: Callable[[], str],
        on_change: Callable[[], None],
        on_open_settings: Callable[[], None] | None = None,
        on_activity: layout.ActivityCallback | None = None,
    ) -> None:
        self._ctx = ctx
        self._state = state
        self._spec = spec
        self._get_idea = get_idea
        self._on_change = on_change
        self._on_activity = on_activity
        self._researching = False
        self._extracting = False
        self._cancel_event: threading.Event | None = None
        self._stop_signal: asyncio.Event | None = None
        self._reader = TrendReaderModal()

        self.container = ui.element("div").classes(LayoutClass.STUDIO_ROLE_PANE)
        with self.container:
            self._build_header(spec)
            self._api_key_banner = layout.api_key_warning_banner(
                "No AI Researcher API key configured. Add your key in Configuration to run trend research.",
                on_open_settings,
            )
            self._build_keyword_bar()
            self._chips_row = primitives.row(wrap=True, gap="xs", shrink=True)
            self._activity_bar = layout.ai_activity_bar(on_stop=self._on_stop_research)
            self._cards_box = ui.element("div").classes(LayoutClass.STUDIO_LIST_SCROLL)

        self.sync_config()

    def _build_header(self, spec: ContextSectionSpec) -> None:
        with primitives.row(justify="between", align="start", shrink=True):
            with primitives.column(gap="xs", full_width=False, grow=True):
                with primitives.row(full_width=False, gap="xs", shrink=True):
                    primitives.heading(spec.label, level=1)
                    self._count_badge = primitives.badge(
                        self._state.section_badge_text(spec),
                        color=ThemeColor.NEUTRAL_BADGE,
                        shrink=True,
                    )
                    # Hide active sources behind an info popover so the workspace stays uncluttered.
                    sources_btn = primitives.icon_button(
                        "info_outline",
                        tooltip="Active trend sources",
                        shrink=True,
                    )
                    with sources_btn, ui.menu().classes("p-3"):
                        self._sources_menu_box = primitives.column(
                            gap="xs", full_width=False
                        ).classes("max-w-[260px]")
                primitives.text(spec.subtitle, tone="muted")

            with primitives.row(full_width=False, gap="xs", shrink=True):
                # Compact pill + menu matches header button height instead of a tall outlined select box.
                with (
                    ui.element("button")
                    .props("type=button")
                    .classes("lips-ctx-trigger")
                    .tooltip(
                        "Time window for trend sources (Any time includes older coverage)"
                    ) as freshness_btn
                ):
                    primitives.icon("schedule", size="xs", color=ThemeColor.PRIMARY)
                    self._freshness_lbl = ui.label("").classes("text-xs")
                    primitives.icon("expand_more", size="xs", color=ThemeColor.MUTED)
                    with ui.menu().classes("p-1") as self._freshness_menu:
                        self._freshness_menu_box = primitives.column(
                            gap="xs", full_width=False
                        ).classes("min-w-[140px]")
                freshness_btn.classes(LayoutClass.SHRINK_0)
                self._clear_btn = primitives.icon_button(
                    "delete_sweep",
                    tooltip="Clear all trend results",
                    shrink=True,
                    on_click=self._on_clear_trends,
                )
                self._research_btn = primitives.button(
                    "Research with AI",
                    icon="auto_awesome",
                    variant="primary",
                    tooltip="Search and synthesize trends with AI",
                    on_click=self._on_research,
                ).classes(f"{LayoutClass.SHRINK_0} {LayoutClass.BTN_AI}")

    def _build_keyword_bar(self) -> None:
        with primitives.row(gap="xs", shrink=True, no_wrap=True):
            self._keyword_input = primitives.text_input(
                "Add topic or keyword",
                placeholder="e.g. coding agents, EU AI Act",
                grow=True,
            )
            self._keyword_input.on("keydown.enter", self._commit_keyword_input)
            self._area_select = primitives.select_input(
                trend_area_selector_options(self._ctx.config.trends.sources),
                label="Area",
                value=AUTO_TREND_AREA,
                width="lg",
                tooltip="Auto picks matching sources, or target one area for new topics",
            )
            self._add_keyword_btn = primitives.icon_button(
                "add",
                color=ThemeColor.PRIMARY,
                tooltip="Add topic",
                shrink=True,
                on_click=self._commit_keyword_input,
            )
            self._extract_btn = primitives.icon_button(
                "auto_awesome",
                color=ThemeColor.PRIMARY,
                tooltip="Extract topics from Idea",
                shrink=True,
                on_click=lambda: self._on_extract_keywords(manual=True),
            )

    def set_visible(self, visible: bool) -> None:
        self.container.set_visibility(visible)

    def sync_badge(self) -> None:
        self._count_badge.set_text(self._state.section_badge_text(self._spec))

    def sync_config(self) -> None:
        if self.container.is_deleted:
            return
        self._api_key_banner.set_visibility(
            not self._ctx.config.researcher_llm.is_configured and not self._ctx.offline
        )
        enabled = [s for s in self._ctx.config.trends.sources if s.enabled]
        self._sources_menu_box.clear()
        with self._sources_menu_box:
            primitives.heading(f"Active Sources ({len(enabled)})", level=2)
            if enabled:
                for src in enabled:
                    primitives.text(
                        f"{src.name} ({src.category})" if src.category else src.name,
                        tone="muted",
                    )
            else:
                primitives.text(
                    "No trend sources enabled in Configuration.", tone="muted"
                )

        options = trend_area_selector_options(self._ctx.config.trends.sources)
        value = (
            self._area_select.value
            if self._area_select.value in options
            else AUTO_TREND_AREA
        )
        days = self._state.effective_trend_recency_days(
            self._ctx.config.trends.recency_days
        )
        self._area_select.set_options(options, value=value)
        self._sync_freshness_menu(days)

    def sync_on_open(self) -> None:
        """Refresh pane widgets without tearing down in-flight async action slots."""
        self.sync_config()
        if not self._extracting:
            self.render_keywords()
        if not self._researching:
            self.render_cards()

    def _notify(self, message: str, **kwargs: Any) -> None:
        if self.container.is_deleted:
            return
        # Bind to the long-lived pane slot so post-await notifications never fail if
        # a transient child control inside the pane was cleared.
        with self.container:
            primitives.notify(message, **kwargs)

    def render_keywords(self) -> None:
        if self._chips_row.is_deleted:
            return
        self._chips_row.clear()
        area_options = trend_area_selector_options(self._ctx.config.trends.sources)
        with self._chips_row:
            if not self._state.trend_keywords:
                primitives.text(
                    "No research topics yet — add a topic or click Extract from Idea.",
                    tone="muted",
                )
                return
            for kw in self._state.trend_keywords:
                self._render_topic_pill(kw, area_options)

    def _render_topic_pill(self, kw: TrendKeyword, area_options: list[str]) -> None:
        current_cls = area_color_class(kw.category)
        pill = ui.element("div").classes(f"{LayoutClass.TOPIC_PILL} {current_cls}")
        with pill:
            area_btn = (
                ui.element("button")
                .props("type=button")
                .classes(LayoutClass.TOPIC_AREA_BTN)
            )
            area_btn.tooltip("Click to change target area")
            with area_btn:
                area_lbl = ui.label(kw.category or AUTO_TREND_AREA)
                primitives.icon("expand_more", size="13px")
                menu = ui.menu().props(Props.MENU_NO_FOCUS)
                with menu:

                    def _select_area(opt: str) -> None:
                        nonlocal current_cls
                        menu.close()
                        if not self._state.set_trend_keyword_category(kw.text, opt):
                            return
                        if pill.is_deleted:
                            return
                        # Update in place so Quasar's QMenu teardown is never interrupted by .clear().
                        new_cls = area_color_class(opt)
                        if new_cls != current_cls:
                            pill.classes(remove=current_cls, add=new_cls)
                            current_cls = new_cls
                        area_lbl.set_text(opt)

                    for option in area_options:
                        ui.menu_item(
                            option,
                            on_click=lambda _, opt=option: _select_area(opt),
                        )
            ui.label(kw.text).classes("font-medium")
            primitives.icon_button(
                "close",
                size="xs",
                color=ThemeColor.MUTED,
                tooltip="Remove topic",
                on_click=lambda _, t=kw.text: self._on_remove_keyword(t),
            )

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
        with self._cards_box:
            if not self._state.trends:
                layout.studio_empty_state(
                    self._spec.icon, self._spec.empty_title, self._spec.empty_hint
                )
                return

            for entry in self._state.trends:
                self._render_trend_card(entry)

    def _render_trend_card(self, entry: TrendContextItem) -> None:
        item = entry.item
        area = item.category.strip()
        card = layout.panel_card(size="compact")
        card.classes(add=area_color_class(area))
        _set_trend_card_selected(card, entry.selected)
        url = _safe_http_url(item.url)
        evidence_count = len([ev for ev in item.evidence if _safe_http_url(ev.url)])
        source_badge = (
            f"{evidence_count} sources"
            if evidence_count > 1
            else item.source_name.strip()
        )
        date_str = format_trend_date(item.published_at)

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
                    if url:
                        with ui.link("", url, new_tab=True).classes(
                            "inline-flex items-center no-underline"
                        ):
                            primitives.icon(
                                "open_in_new",
                                size="18px",
                                color=ThemeColor.PRIMARY,
                            ).tooltip("Open primary source")
                    primitives.icon_button(
                        "delete",
                        color=ThemeColor.NEGATIVE,
                        tooltip="Remove",
                        shrink=True,
                        on_click=lambda _, t=entry: self._on_remove(t),
                    )

            if area or source_badge or date_str:
                with (
                    ui.element("div").classes(LayoutClass.CARD_FOOTER_INDENT),
                    primitives.row(gap="xs", wrap=True, shrink=True),
                ):
                    _render_trend_meta_pills(area, source_badge, date_str)

            summary = item.summary.strip()
            has_depth = bool(
                item.details.strip()
                or item.key_takeaways
                or item.linkedin_angle.strip()
                or evidence_count > 1
            )
            if summary or has_depth:
                with ui.element("div").classes(LayoutClass.CARD_FOOTER_INDENT):
                    if summary:
                        summary_lbl = primitives.text(summary, tone="muted")
                        summary_lbl.classes(LayoutClass.CURSOR_POINTER)
                        summary_lbl.on(
                            "click", lambda _, it=item: self._reader.open(it)
                        )
                    if has_depth:
                        more_text = (
                            f"View trend brief ({evidence_count} sources) →"
                            if evidence_count > 1
                            else "View full trend brief →"
                        )
                        more_lbl = ui.label(more_text).classes(
                            f"{LayoutClass.LINK} text-[11.5px] mt-0.5 cursor-pointer"
                        )
                        more_lbl.on("click", lambda _, it=item: self._reader.open(it))

    def _selected_area(self) -> str:
        raw = str(self._area_select.value or "").strip()
        return "" if not raw or raw == AUTO_TREND_AREA else raw

    def _sync_freshness_menu(self, active_days: int) -> None:
        freshness_options = trend_freshness_options(active_days)
        active_key = str(active_days)
        self._freshness_lbl.set_text(
            freshness_options.get(active_key, f"Past {active_days} days")
        )
        self._freshness_menu_box.clear()
        with self._freshness_menu_box:
            for key, label in freshness_options.items():
                is_active = key == active_key
                item = ui.item(
                    on_click=lambda _, d=int(key): self._select_freshness(d)
                ).props("dense clickable v-close-popup")
                if is_active:
                    item.classes("text-primary font-medium")
                with item, ui.item_section():
                    ui.label(label).classes("text-xs")

    def _select_freshness(self, days: int) -> None:
        self._state.set_trend_recency_days(days)
        self._sync_freshness_menu(days)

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
        self._notify("Cleared trend briefs.", type="info")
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
            self._notify("No topics could be extracted from the Idea.", type="info")
            return
        added = self._state.merge_trend_keywords(keywords)
        if not added:
            self._notify("All extracted topics are already listed.", type="info")
            return
        self._notify(f"Added {len(added)} topic(s) from Idea.", type="positive")
        self.render_keywords()

    async def _on_extract_keywords(self, *, manual: bool) -> None:
        if self._extracting or self.container.is_deleted:
            return
        idea = self._get_idea().strip()
        if not idea:
            if manual:
                self._notify("Write an idea first.", type="warning")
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
                self._notify(f"Failed to extract topics: {exc}", type="negative")
                return
            finally:
                self._extracting = False

            if self.container.is_deleted:
                return
            with self.container:
                self._apply_extracted_keywords(keywords, manual=manual)

        await layout.run_with_disabled([self._extract_btn], _extract)

    def _on_toggle(
        self, target: TrendContextItem, checked: bool, card: ui.card
    ) -> None:
        self._state.toggle_trend(target, checked)
        if not card.is_deleted:
            _set_trend_card_selected(card, checked)
        self._on_change()

    def _on_remove(self, target: TrendContextItem) -> None:
        self._state.remove_trend(target)
        self.render_cards()
        self._on_change()

    def _on_stop_research(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
        if self._stop_signal is not None:
            self._stop_signal.set()

    def _report_activity(self, label: str | None) -> None:
        if self._on_activity is not None:
            self._on_activity("trends", label)

    async def _await_cancellable_research(
        self,
        groups: list[tuple[str, str]],
        full_query: str,
        recency_days: int,
    ) -> tuple[list[TrendItem], list[str], bool]:
        """Run trend research in a worker thread, returning early with partial items if stopped."""
        cancel_event = threading.Event()
        stop_signal = asyncio.Event()
        partial_items: dict[str, TrendItem] = {}
        self._cancel_event = cancel_event
        self._stop_signal = stop_signal

        def _on_progress(stage: str) -> None:
            if not cancel_event.is_set():
                self._activity_bar.set_stage(stage)

        research_task = asyncio.create_task(
            run_blocking(
                lambda: self._ctx.trend_research_service.research_groups(
                    groups,
                    full_query=full_query,
                    recency_days=recency_days,
                    cancel_event=cancel_event,
                    partial_items=partial_items,
                    on_progress=_on_progress,
                ),
                ctx=self._ctx,
            )
        )
        stop_task = asyncio.create_task(stop_signal.wait())
        done, _ = await asyncio.wait(
            {research_task, stop_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        if stop_task in done and research_task not in done:
            # Quietly consume any late exception once the background thread finishes.
            research_task.add_done_callback(
                lambda t: t.exception() if not t.cancelled() else None
            )
            cap = self._ctx.config.trends.max_results
            return list(partial_items.values())[:cap], [], True
        stop_task.cancel()
        result = research_task.result()
        return list(result.items), list(result.warnings), False

    async def _on_research(self) -> None:
        if self._researching:
            return
        self._commit_keyword_input()
        groups = self._state.trend_keyword_groups()
        full_query = self._state.trend_search_query()
        if not groups or not full_query:
            self._notify(
                "Add at least one topic or click Extract from Idea before researching.",
                type="warning",
            )
            return

        recency_days = self._state.effective_trend_recency_days(
            self._ctx.config.trends.recency_days
        )

        async def _research() -> None:
            self._researching = True
            try:
                self._activity_bar.start("Starting trend research...")
                self._report_activity("Researching trends...")
                (
                    result_items,
                    result_warnings,
                    stopped_early,
                ) = await self._await_cancellable_research(
                    groups, full_query, recency_days
                )
            except ConfigurationError as exc:
                message = f"{exc} {exc.hint}" if exc.hint else str(exc)
                self._notify(message, type="warning", timeout=8000)
                return
            except TrendResearchError as exc:
                message = str(exc) or "Trend research failed. Please try again."
                self._notify(message, type="negative", timeout=8000)
                return
            except Exception:
                logger.exception("Unexpected trend research failure")
                self._notify(
                    "Trend research failed. Please try again.", type="negative"
                )
                return
            finally:
                self._researching = False
                self._cancel_event = None
                self._stop_signal = None
                self._activity_bar.stop()
                self._report_activity(None)

            if self.container.is_deleted:
                return

            self._state.merge_trend_results(result_items)
            for warning in result_warnings:
                self._notify(warning, type="warning", timeout=8000)
            if stopped_early:
                msg = (
                    f"Research stopped — showing {len(result_items)} item(s) found so far."
                    if result_items
                    else "Research stopped."
                )
                self._notify(msg, type="info")
            elif result_items:
                self._notify(
                    f"Synthesized {len(result_items)} trend brief(s). Check items to include in your draft.",
                    type="positive",
                )
            else:
                self._notify(
                    "No trends found for these topics and freshness window.",
                    type="info",
                )

            with self.container:
                self.render_cards()
                self._on_change()

        await layout.run_with_disabled([self._research_btn], _research, loading=False)
