from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Generator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from nicegui import ui

from linkedin_post_studio.config import EMBEDDING_MODEL_PRESETS
from linkedin_post_studio.ui.gui import primitives, styles
from linkedin_post_studio.ui.gui.helpers import (
    GITHUB_REPO_URL,
    TaskTracker,
    fetch_github_star_count,
    format_star_count,
    run_blocking,
)
from linkedin_post_studio.ui.gui.styles import LayoutClass, Props, ThemeColor

if TYPE_CHECKING:
    from linkedin_post_studio.app_context import AppContext

_EMBEDDING_SIZE_HINTS: dict[str, str] = {
    preset.model_name: preset.size_hint for preset in EMBEDDING_MODEL_PRESETS
}

CardSize = Literal["md", "sm", "fill", "compact", "interactive"]
CardAccent = Literal["manual", "suggested"]
ModalSize = Literal["md", "lg", "xl", "studio"]
SplitRatio = Literal["equal", "2:3"]
FilterMenuSize = Literal["sm", "md", "dropdown"]
FilterMenuAnchor = Literal["left", "right"]

_CARD_CLASS_MAP: dict[CardSize, str] = {
    "md": LayoutClass.CARD_MD,
    "sm": LayoutClass.CARD_SM,
    "fill": LayoutClass.CARD_FILL,
    "compact": LayoutClass.CARD_COMPACT_ITEM,
    "interactive": LayoutClass.CARD_INTERACTIVE,
}
_ACCENT_CLASS_MAP: dict[CardAccent, str] = {
    "manual": LayoutClass.ACCENT_MANUAL,
    "suggested": LayoutClass.ACCENT_SUGGESTED,
}


@dataclass(frozen=True)
class TabSpec:
    label: str
    icon: str
    build: Callable[[], Any]


ActivityCallback = Callable[[str, str | None], None]


@dataclass
class TabNavigator:
    """Handle for programmatically switching tabs and showing header AI activity."""

    tab_panels: ui.tab_panels
    tab_labels: frozenset[str]
    _activity_pill: ui.element | None = field(default=None, repr=False)
    _activity_label: ui.label | None = field(default=None, repr=False)
    _activities: dict[str, str] = field(default_factory=dict, repr=False)

    def select_tab(self, label: str) -> None:
        if self.tab_panels.is_deleted:
            return
        if label not in self.tab_labels:
            raise KeyError(f"Unknown tab: {label!r}")
        self.tab_panels.set_value(label)

    def set_activity(self, key: str, label: str | None) -> None:
        """Show or clear a keyed AI activity indicator in the persistent app header."""
        if label:
            self._activities[key] = label
        else:
            self._activities.pop(key, None)
        if (
            self._activity_pill is None
            or self._activity_label is None
            or self._activity_pill.is_deleted
            or self._activity_label.is_deleted
        ):
            return
        if not self._activities:
            self._activity_pill.set_visibility(False)
            return
        if len(self._activities) == 1:
            text = next(iter(self._activities.values()))
        else:
            text = f"{len(self._activities)} AI tasks running..."
        self._activity_label.set_text(text)
        self._activity_pill.set_visibility(True)


def _format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    mins, secs = divmod(total, 60)
    return f"{mins}:{secs:02d}"


class AiActivityBar:
    """Polished status bar for long-running AI operations with live stage, elapsed timer, and Stop."""

    def __init__(self, on_stop: Callable[[], Any]) -> None:
        self._stage = ""
        self._started_at = 0.0
        self._timer: ui.timer | None = None

        self.container = ui.element("div").classes(LayoutClass.AI_ACTIVITY_BAR)
        self.container.set_visibility(False)
        with self.container:
            with primitives.row(full_width=False, gap="sm", no_wrap=True).classes(
                LayoutClass.GROW_FLEX
            ):
                ui.spinner("dots", size="sm", color=ThemeColor.PRIMARY)
                self._stage_lbl = primitives.text("", tone="body").classes(
                    f"{LayoutClass.GROW_FLEX} truncate"
                )
            with primitives.row(full_width=False, gap="xs", shrink=True, no_wrap=True):
                self._elapsed_lbl = ui.label("0:00").classes(LayoutClass.ELAPSED_PILL)
                primitives.button(
                    "Stop",
                    icon="stop",
                    variant="outline",
                    size="xs",
                    on_click=on_stop,
                )
        on_client_delete(self.stop)

    def start(self, stage: str) -> None:
        if self.container.is_deleted:
            return
        self._stage = stage
        self._started_at = time.monotonic()
        self._stage_lbl.set_text(stage)
        self._elapsed_lbl.set_text("0:00")
        self.container.set_visibility(True)
        self._cancel_timer()
        with self.container:
            self._timer = ui.timer(1.0, self._tick)

    def set_stage(self, stage: str) -> None:
        """Thread-safe stage update; rendered on the UI loop by the next timer tick."""
        self._stage = stage

    def stop(self) -> None:
        self._cancel_timer()
        if not self.container.is_deleted:
            self.container.set_visibility(False)

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _tick(self) -> None:
        if self.container.is_deleted:
            self._cancel_timer()
            return
        self._stage_lbl.set_text(self._stage)
        self._elapsed_lbl.set_text(_format_elapsed(time.monotonic() - self._started_at))


@dataclass(frozen=True)
class ModalHeader:
    """Handles for updating a modal header's title, metadata, badge, or right actions."""

    row: ui.row
    title_label: ui.label
    meta_label: ui.label | None
    badge: ui.badge | None
    actions_row: ui.row


@dataclass(frozen=True)
class PaginationBar:
    """Handles for synchronizing a pagination bar from page state."""

    label: ui.label
    prev_btn: ui.button
    next_btn: ui.button

    def sync(self, page: int, *, can_prev: bool, can_next: bool) -> None:
        self.label.set_text(f"Page {page}")
        self.prev_btn.set_enabled(can_prev)
        self.next_btn.set_enabled(can_next)


_SELECTION_COPY_MENU_HTML = """
<script>
(() => {
  if (window.__lipsCopyMenuInit) return;
  window.__lipsCopyMenuInit = true;
  let menu = null;
  const hide = () => { if (menu) { menu.remove(); menu = null; } };
  const getSelectedText = () => {
    const active = document.activeElement;
    if (active && (active.tagName === 'TEXTAREA' || active.tagName === 'INPUT')) {
      const s = active.selectionStart, e = active.selectionEnd;
      if (typeof s === 'number' && typeof e === 'number' && e > s) {
        return active.value.slice(s, e);
      }
    }
    return (window.getSelection() || '').toString();
  };
  document.addEventListener('contextmenu', (ev) => {
    hide();
    const text = getSelectedText();
    if (!text || !text.trim()) return;
    ev.preventDefault();
    menu = document.createElement('div');
    menu.className = 'lips-context-menu';
    menu.style.left = Math.min(ev.clientX, window.innerWidth - 130) + 'px';
    menu.style.top = Math.min(ev.clientY, window.innerHeight - 48) + 'px';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'lips-context-menu-btn';
    btn.textContent = 'Copy';
    btn.addEventListener('mousedown', (e) => {
      e.preventDefault();
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).catch(() => document.execCommand('copy'));
      } else {
        document.execCommand('copy');
      }
      hide();
    });
    menu.appendChild(btn);
    document.body.appendChild(menu);
  });
  document.addEventListener('mousedown', (ev) => { if (menu && !menu.contains(ev.target)) hide(); });
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') hide(); });
  window.addEventListener('scroll', hide, true);
})();
</script>
"""


def app_shell(title: str, icon: str | Path, tabs: Sequence[TabSpec]) -> TabNavigator:
    ui.add_css(styles.GLOBAL_CSS)
    ui.add_body_html(_SELECTION_COPY_MENU_HTML)
    ui.colors(
        primary=styles.COLOR_PRIMARY,
        secondary=styles.COLOR_SECONDARY,
        accent=styles.COLOR_ACCENT,
        positive=styles.COLOR_POSITIVE,
        warning=styles.COLOR_WARNING,
        negative=styles.COLOR_NEGATIVE,
    )
    dark = ui.dark_mode(value=True)

    with ui.column().classes(LayoutClass.APP_SHELL_COL):
        with (
            ui.element("header").classes(LayoutClass.APP_HEADER),
            ui.row().classes(LayoutClass.APP_HEADER_INNER),
        ):
            with primitives.row(full_width=False, shrink=True, gap="xs"):
                if isinstance(icon, Path):
                    ui.image(icon).classes(LayoutClass.APP_LOGO)
                else:
                    primitives.icon(icon, size="xs", color=ThemeColor.PRIMARY)
                ui.label(title).classes(LayoutClass.APP_TITLE)

            with primitives.row(full_width=False, shrink=True, gap="sm"):
                with (
                    ui.tabs()
                    .classes(LayoutClass.APP_TAB_BAR)
                    .props(Props.TABS_HEADER) as tab_bar
                ):
                    tab_widgets = []
                    for spec in tabs:
                        tab_w = ui.tab(spec.label, icon=spec.icon)
                        tab_w.tooltip(spec.label)
                        tab_widgets.append(tab_w)

                header_activity_pill = ui.element("div").classes(
                    LayoutClass.HEADER_ACTIVITY
                )
                header_activity_pill.set_visibility(False)
                with header_activity_pill:
                    ui.spinner("dots", size="14px", color=ThemeColor.PRIMARY)
                    header_activity_lbl = ui.label("")

                theme_btn = primitives.icon_button(
                    "light_mode", tooltip="Toggle dark / light theme"
                )

                def _toggle_theme() -> None:
                    dark.toggle()
                    primitives.set_button_icon(
                        theme_btn, "light_mode" if dark.value else "dark_mode"
                    )

                theme_btn.on_click(_toggle_theme)

                with (
                    ui.link("", GITHUB_REPO_URL, new_tab=True)
                    .classes("lips-star-btn")
                    .tooltip("Star LinkedIn Post Studio on GitHub")
                ):
                    primitives.icon("star_outline", size="xs", color=ThemeColor.WARNING)
                    ui.label("Star").classes("text-xs font-medium")
                    star_count_lbl = ui.label("").classes("lips-star-count")
                    star_count_lbl.set_visibility(False)

                star_tasks = TaskTracker()
                on_client_delete(star_tasks.cancel_all)

                async def _load_star_count() -> None:
                    count = await asyncio.to_thread(fetch_github_star_count)
                    if count is None or star_count_lbl.is_deleted:
                        return
                    star_count_lbl.set_text(format_star_count(count))
                    star_count_lbl.set_visibility(True)

                star_tasks.schedule(_load_star_count())

        with ui.tab_panels(tab_bar, value=tab_widgets[0]).classes(
            LayoutClass.APP_TAB_PANELS
        ) as tab_panels:
            for tab_widget, spec in zip(tab_widgets, tabs, strict=True):
                with ui.tab_panel(tab_widget).classes(LayoutClass.PANEL_FIXED):
                    spec.build()

    return TabNavigator(
        tab_panels=tab_panels,
        tab_labels=frozenset(spec.label for spec in tabs),
        _activity_pill=header_activity_pill,
        _activity_label=header_activity_lbl,
    )


def page_container() -> ui.column:
    return ui.column().classes(LayoutClass.PAGE_FLUID_FILL)


def split_workspace(*, ratio: SplitRatio = "equal") -> ui.element:
    cls = LayoutClass.SPLIT_EQUAL if ratio == "equal" else LayoutClass.SPLIT_2_3
    return ui.element("div").classes(cls)


def panel_card(
    *,
    size: CardSize = "md",
    accent: CardAccent | None = None,
) -> ui.card:
    parts = [_CARD_CLASS_MAP[size]]
    if accent is not None:
        parts.append(_ACCENT_CLASS_MAP[accent])
    return ui.card().classes(" ".join(parts))


def confirm_dialog(
    title: str,
    message: str,
    confirm_label: str,
    *,
    icon: str | None = None,
    color: str = ThemeColor.NEGATIVE,
) -> tuple[ui.dialog, ui.button, ui.button]:
    """Build a compact confirmation dialog returning (dialog, confirm_btn, cancel_btn)."""
    with modal_dialog(size="md", blur="blur(3px)") as (dialog, _):
        primitives.heading(title, level=1)
        primitives.text(message, tone="muted")
        with primitives.row(justify="end", gap="sm"):
            cancel_btn = primitives.button(
                "Cancel", variant="flat", on_click=dialog.close
            )
            confirm_btn = primitives.button(
                confirm_label,
                icon=icon,
                variant="outline",
                color=color,
            )
    return dialog, confirm_btn, cancel_btn


def warning_expansion(title: str = "Errors") -> tuple[ui.expansion, ui.column]:
    exp = ui.expansion(title, icon="warning").classes(LayoutClass.WARNING_EXPANSION)
    exp.props(Props.DENSE)
    exp.set_visibility(False)
    with exp:
        inner = primitives.column(gap="xs")
    return exp, inner


def search_results_panel() -> tuple[ui.column, ui.label, ui.column]:
    panel = ui.column().classes(LayoutClass.SEARCH_PANEL)
    panel.set_visibility(False)
    with panel:
        info = primitives.text("", tone="muted")
        box = ui.column().classes(LayoutClass.SEARCH_BOX)
    return panel, info, box


@contextmanager
def modal_dialog(
    size: ModalSize = "lg",
    *,
    blur: str = "blur(2px)",
) -> Generator[tuple[ui.dialog, ui.card], None, None]:
    dialog = ui.dialog().props(f"backdrop-filter='{blur}'")
    with dialog, ui.card().classes(LayoutClass.MODAL_WIDTHS[size]) as card:
        yield dialog, card


def modal_header(
    title: str,
    on_close: Callable[..., Any],
    *,
    icon: str | None = None,
    meta: str | None = None,
    badge_text: str | None = None,
    badge_color: str = ThemeColor.MUTED,
    show_meta: bool = False,
    show_badge: bool = False,
    level: int = 1,
) -> ModalHeader:
    with primitives.row(justify="between", shrink=True, no_wrap=True) as row_widget:
        with ui.row().classes(LayoutClass.MODAL_HEADER_LEFT):
            if icon:
                primitives.icon(icon, size="sm", color=ThemeColor.PRIMARY)
            title_label = primitives.heading(title, level=level)
            meta_label = (
                primitives.text(meta or "", tone="muted", shrink=True)
                if (show_meta or meta is not None)
                else None
            )
        with primitives.row(full_width=False, shrink=True, gap="xs", no_wrap=True):
            badge = (
                primitives.badge(badge_text or "", color=badge_color, shrink=True)
                if (show_badge or badge_text is not None)
                else None
            )
            # Keep custom actions before the close button so '×' stays rightmost.
            actions_row = primitives.row(
                full_width=False, shrink=True, gap="xs", no_wrap=True
            )
            primitives.icon_button("close", on_click=on_close)
    return ModalHeader(
        row=row_widget,
        title_label=title_label,
        meta_label=meta_label,
        badge=badge,
        actions_row=actions_row,
    )


def warning_banner(
    message: str,
    *,
    icon: str = "warning_amber",
    icon_color: str = ThemeColor.WARNING,
) -> tuple[ui.row, ui.label]:
    banner = ui.row().classes(LayoutClass.BANNER_WARNING)
    with banner:
        primitives.icon(icon, size="xs", color=icon_color)
        label = ui.label(message).classes(LayoutClass.BANNER_TEXT)
    return banner, label


def api_key_warning_banner(
    message: str,
    on_open_settings: Callable[[], None] | None,
) -> ui.row:
    """Warning banner with an optional 'Configure API Key' action button."""
    banner, _ = warning_banner(message)
    if on_open_settings is not None:
        with banner:
            primitives.button(
                "Configure API Key",
                icon="settings",
                variant="outline",
                size="sm",
                on_click=on_open_settings,
            ).classes(LayoutClass.SHRINK_0)
    return banner


def studio_empty_state(icon: str, title: str, hint: str) -> None:
    """Centered empty-state box used inside studio drawer panes."""
    with ui.element("div").classes(LayoutClass.STUDIO_EMPTY_BOX):
        primitives.icon(icon, size="28px", color=ThemeColor.MUTED)
        primitives.heading(title, level=2)
        primitives.text(hint, tone="muted")


def pagination_bar(
    initial_text: str,
    on_prev: Callable[..., Any],
    on_next: Callable[..., Any],
) -> PaginationBar:
    with primitives.row(full_width=False, shrink=True, gap="xs", no_wrap=True):
        prev_btn = primitives.icon_button(
            "chevron_left", tooltip="Previous page", on_click=on_prev
        )
        page_label = primitives.text(initial_text, tone="mono", shrink=True)
        next_btn = primitives.icon_button(
            "chevron_right", tooltip="Next page", on_click=on_next
        )
    return PaginationBar(label=page_label, prev_btn=prev_btn, next_btn=next_btn)


async def run_with_disabled[T](
    buttons: Sequence[ui.button],
    fn: Callable[[], Awaitable[T]],
    *,
    loading: bool = True,
) -> T:
    """Disable buttons while awaiting fn; buttons[0] receives the loading spinner when loading=True."""
    for btn in buttons:
        btn.disable()
    primary = buttons[0] if loading and buttons else None
    if primary is not None:
        primary.props("loading")
    try:
        return await fn()
    finally:
        if primary is not None and not primary.is_deleted:
            primary.props(remove="loading")
        for btn in buttons:
            if not btn.is_deleted:
                btn.enable()


async def run_with_embedding_feedback[T](ctx: AppContext, fn: Callable[[], T]) -> T:
    """Run a blocking embedding operation, showing a persistent spinner on first-run download."""
    notification: ui.notification | None = None
    if not ctx.embedding_model_is_cached():
        model = ctx.config.embedding.model_name
        size_hint = _EMBEDDING_SIZE_HINTS.get(model)
        size_suffix = f" ({size_hint})" if size_hint else ""
        notification = ui.notification(
            f"Downloading embedding model {model}{size_suffix} on first use...",
            spinner=True,
            timeout=None,
            type="info",
        )
    try:
        return await run_blocking(fn, ctx=ctx)
    finally:
        if notification is not None and not notification.is_deleted:
            # Client may have disconnected while the background download was running.
            with suppress(RuntimeError):
                notification.dismiss()


async def reembed_stale_posts_with_feedback(
    ctx: AppContext,
    container: ui.element,
    *,
    message: str,
    error_prefix: str = "Failed to update embeddings",
) -> int | None:
    """Re-embed stale posts with a spinner notification; returns updated count or None on failure."""
    if ctx.offline or container.is_deleted:
        return None
    with container:
        notice = ui.notification(
            message,
            spinner=True,
            timeout=None,
            type="info",
        )
        try:
            return await run_with_embedding_feedback(
                ctx,
                lambda: ctx.post_store_manager.reembed_stale_posts(
                    ctx.config.embedding.model_name
                ),
            )
        except Exception as exc:
            if not container.is_deleted:
                primitives.notify(f"{error_prefix}: {exc}", type="negative")
            return None
        finally:
            if not notice.is_deleted:
                with suppress(RuntimeError):
                    notice.dismiss()


_FILTER_MENU_SIZE_MAP: dict[FilterMenuSize, str] = {
    "sm": LayoutClass.FILTER_MENU_SM,
    "md": LayoutClass.FILTER_MENU_CARD,
    "dropdown": LayoutClass.FILTER_MENU_DROPDOWN,
}
_FILTER_MENU_ANCHOR_MAP: dict[FilterMenuAnchor, str] = {
    "left": "anchor='bottom left' self='top left'",
    "right": "anchor='bottom right' self='top right'",
}


@contextmanager
def filter_menu(
    *,
    size: FilterMenuSize = "md",
    anchor: FilterMenuAnchor = "left",
    fit: bool = True,
    no_focus: bool = False,
) -> Generator[ui.menu, None, None]:
    props = [_FILTER_MENU_ANCHOR_MAP[anchor]]
    if fit:
        props.append(Props.MENU_FIT)
    if no_focus:
        # Prevent QMenu from stealing focus away from embedded search inputs.
        props.append(Props.MENU_NO_FOCUS)
    menu = ui.menu().props(" ".join(props))
    with menu, ui.column().classes(_FILTER_MENU_SIZE_MAP[size]):
        yield menu


def on_client_delete(callback: Callable[[], None]) -> None:
    """Register a cleanup callback for when the current NiceGUI client is deleted."""
    try:
        # Use on_delete rather than on_disconnect: brief WebSocket reconnects fire
        # on_disconnect and would drop the listener for a still-alive browser tab.
        ui.context.client.on_delete(callback)
    except RuntimeError:
        # Allow direct construction outside an active NiceGUI client context.
        pass
