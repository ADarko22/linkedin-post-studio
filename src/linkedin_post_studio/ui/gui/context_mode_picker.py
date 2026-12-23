from __future__ import annotations

from collections.abc import Callable, Sequence

from nicegui import ui

from linkedin_post_studio.ui.gui import primitives
from linkedin_post_studio.ui.gui.draft_context_state import ContextModeOption
from linkedin_post_studio.ui.gui.styles import LayoutClass, ThemeColor, mode_color_class


def _set_check_visible(icon: ui.icon, visible: bool) -> None:
    # Reserve the icon's layout width via `invisible` instead of `set_visibility(False)`
    # so toggling selection never shifts description line wraps across menu rows.
    if visible:
        icon.classes(remove="invisible")
    else:
        icon.classes(add="invisible")


class _ContextModePicker:
    """Renders a mode trigger pill, inline hint, and in-place updating popover menu."""

    def __init__(
        self,
        options: Sequence[ContextModeOption],
        current: ContextModeOption,
        *,
        on_select: Callable[[ContextModeOption], None],
    ) -> None:
        self._options = options
        self._on_select = on_select
        self._active_value = current.value
        self._current_color = mode_color_class(current.value)
        self._option_widgets: list[tuple[str, ui.element, ui.icon]] = []

    def render(self, current: ContextModeOption) -> None:
        with primitives.row(align="center", gap="sm", wrap=True):
            trigger_cls = (
                f"{LayoutClass.MODE_TRIGGER} {self._current_color}"
                if self._current_color
                else LayoutClass.MODE_TRIGGER
            )
            self._trigger = (
                ui.element("button").props("type=button").classes(trigger_cls)
            )
            with self._trigger:
                self._trigger_icon = primitives.icon(current.icon, size="15px")
                self._trigger_label = ui.label(current.label)
                primitives.icon("expand_more", size="15px")
                self._menu = ui.menu().props(
                    'anchor="bottom left" self="top left" :offset="[0, 4]"'
                )
            self._inline_desc = ui.label(current.description).classes(
                LayoutClass.MODE_INLINE_DESC
            )

        with self._menu, ui.column().classes(LayoutClass.MODE_MENU_CARD):
            for opt in self._options:
                self._render_option_row(opt)

    def _render_option_row(self, opt: ContextModeOption) -> None:
        is_active = opt.value == self._active_value
        opt_color = mode_color_class(opt.value)
        row_cls = (
            f"{LayoutClass.MODE_OPTION_ROW} {opt_color}"
            if opt_color
            else LayoutClass.MODE_OPTION_ROW
        )
        row_el = (
            ui.element("div")
            .props(
                f"tabindex=0 role=menuitemradio "
                f"aria-checked={'true' if is_active else 'false'}"
            )
            .classes(row_cls)
        )
        if is_active:
            row_el.classes(add=LayoutClass.MODE_OPTION_ACTIVE)
        with row_el:
            primitives.icon(opt.icon, size="16px").classes(
                f"lips-mode-option-icon {LayoutClass.SHRINK_0} mt-0.5"
            )
            with primitives.column(gap="xs", full_width=False, grow=True):
                primitives.heading(opt.label, level=2)
                ui.label(opt.description).classes(LayoutClass.MODE_OPTION_DESC)
            check_icon = primitives.icon(
                "check", size="16px", color=ThemeColor.PRIMARY
            ).classes(f"lips-mode-option-icon {LayoutClass.SHRINK_0} mt-0.5")
            _set_check_visible(check_icon, is_active)
        row_el.on("click", lambda _, chosen=opt: self._select(chosen))
        row_el.on("keydown.enter.prevent", lambda _, chosen=opt: self._select(chosen))
        row_el.on("keydown.space.prevent", lambda _, chosen=opt: self._select(chosen))
        self._option_widgets.append((opt.value, row_el, check_icon))

    def _sync_trigger_color(self, new_color: str) -> None:
        if new_color == self._current_color:
            return
        if self._current_color:
            self._trigger.classes(remove=self._current_color)
        if new_color:
            self._trigger.classes(add=new_color)
        self._current_color = new_color

    def _sync_active_rows(self, chosen_value: str) -> None:
        for opt_val, row_el, check_icon in self._option_widgets:
            is_active = opt_val == chosen_value
            if is_active:
                row_el.classes(add=LayoutClass.MODE_OPTION_ACTIVE)
            else:
                row_el.classes(remove=LayoutClass.MODE_OPTION_ACTIVE)
            row_el.props(f"aria-checked={'true' if is_active else 'false'}")
            _set_check_visible(check_icon, is_active)

    def _select(self, chosen: ContextModeOption) -> None:
        if chosen.value == self._active_value:
            self._menu.close()
            return
        self._on_select(chosen)
        if self._trigger.is_deleted:
            return
        self._active_value = chosen.value
        self._sync_trigger_color(mode_color_class(chosen.value))
        primitives.set_icon_name(self._trigger_icon, chosen.icon)
        self._trigger_label.set_text(chosen.label)
        self._inline_desc.set_text(chosen.description)
        self._sync_active_rows(chosen.value)
        self._menu.close()


def render_context_mode_picker(
    options: Sequence[ContextModeOption],
    current: ContextModeOption,
    *,
    on_select: Callable[[ContextModeOption], None],
) -> None:
    """Render a mode trigger pill, inline plain-English hint, and descriptive popover.

    Selection updates the trigger, active menu checkmark, and inline hint in-place so
    parent card lists never need to `.clear()` (preventing scroll jumps and teleported
    QMenu teardown glitches).
    """
    if not options:
        raise ValueError("options must not be empty")
    _ContextModePicker(options, current, on_select=on_select).render(current)
