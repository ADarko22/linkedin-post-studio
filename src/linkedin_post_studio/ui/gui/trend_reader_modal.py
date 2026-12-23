"""Detail modal and shared metadata helpers for synthesized web trend briefs."""

from __future__ import annotations

from urllib.parse import urlsplit

from nicegui import ui

from linkedin_post_studio.domain.trends import TrendItem
from linkedin_post_studio.ui.gui import layout, primitives
from linkedin_post_studio.ui.gui.formatting import format_trend_date
from linkedin_post_studio.ui.gui.styles import (
    LayoutClass,
    ThemeColor,
    area_color_class,
)


def safe_http_url(raw: str) -> str:
    url = raw.strip()
    parsed = urlsplit(url)
    return url if parsed.scheme in {"http", "https"} and parsed.netloc else ""


def render_trend_meta_pills(area: str, source_badge: str, date_str: str) -> bool:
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


def _brief_section_header(
    icon: str, title: str, *, color: str = ThemeColor.PRIMARY
) -> None:
    with primitives.row(full_width=False, gap="xs", shrink=True):
        primitives.icon(icon, size="16px", color=color)
        ui.label(title).classes(LayoutClass.FILTER_SECTION_LABEL)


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
        if url := safe_http_url(item.url):
            parts.append(url)
        primitives.copy_to_clipboard("\n\n".join(parts))

    def open(self, item: TrendItem) -> None:
        self._current_item = item
        self._title.set_text(item.title)
        self._meta_row.clear()
        with self._meta_row:
            has_meta = render_trend_meta_pills(
                item.category.strip(),
                item.source_name.strip(),
                format_trend_date(item.published_at),
            )
        self._meta_row.set_visibility(has_meta)

        self._body.clear()
        with self._body:
            self._render_body(item)

        url = safe_http_url(item.url)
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
        self._render_analysis(item)
        self._render_takeaways(item)
        if angle := item.linkedin_angle.strip():
            with ui.element("div").classes(LayoutClass.ANGLE_BOX):
                _brief_section_header(
                    "lightbulb", "LINKEDIN ANGLE", color=ThemeColor.WARNING
                )
                ui.label(angle).classes(LayoutClass.BRIEF_LEAD)
        self._render_sources(item)

    @staticmethod
    def _render_analysis(item: TrendItem) -> None:
        summary = item.summary.strip()
        details = item.details.strip()
        if not summary and not details:
            primitives.text("No analysis provided.", tone="muted")
            return
        with primitives.column(gap="sm"):
            _brief_section_header("trending_up", "TREND ANALYSIS")
            if summary:
                ui.label(summary).classes(LayoutClass.BRIEF_LEAD)
            if details and details != summary:
                primitives.text(details, tone="prose")

    @staticmethod
    def _render_takeaways(item: TrendItem) -> None:
        takeaways = [pt.strip() for pt in item.key_takeaways if pt.strip()]
        if not takeaways:
            return
        with ui.element("div").classes(LayoutClass.BRIEF_TAKEAWAYS):
            _brief_section_header(
                "fact_check", "KEY TAKEAWAYS", color=ThemeColor.POSITIVE
            )
            for point in takeaways:
                with primitives.row(align="start", gap="sm", no_wrap=True):
                    primitives.icon(
                        "check_circle_outline",
                        size="15px",
                        color=ThemeColor.POSITIVE,
                    ).classes("mt-0.5 shrink-0")
                    primitives.text(point, tone="body").classes(LayoutClass.GROW_FLEX)

    @staticmethod
    def _render_sources(item: TrendItem) -> None:
        evidence_links = [
            (ev, ev_url) for ev in item.evidence if (ev_url := safe_http_url(ev.url))
        ]
        if evidence_links:
            with primitives.column(gap="xs"):
                _brief_section_header(
                    "link", f"BACKING SOURCES ({len(evidence_links)})"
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
            return
        if primary_url := safe_http_url(item.url):
            with primitives.column(gap="xs"):
                _brief_section_header("link", "SOURCE")
                with ui.element("div").classes(LayoutClass.BRIEF_SOURCE_ROW):
                    ui.link(primary_url, primary_url, new_tab=True).classes(
                        f"{LayoutClass.LINK} {LayoutClass.BREAK_ALL}"
                    )
