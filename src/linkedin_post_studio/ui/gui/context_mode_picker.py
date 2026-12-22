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


def render_context_mode_picker(
    options: Sequence[ContextModeOption],
    current: ContextModeOption,
    *,
    on_select: Callable[[ContextModeOption], None],
    tooltip: str | None = None,
) -> None:
    """Render a mode trigger pill, inline plain-English hint, and descriptive popover.

    Selection updates the trigger, active menu checkmark, and inline hint in-place so
    parent card lists never need to `.clear()` (preventing scroll jumps and teleported
    QMenu teardown glitches).
    """
    if not options:
        raise ValueError("options must not be empty")

    active_value = current.value
    current_color = mode_color_class(current.value)
    option_widgets: list[tuple[str, ui.element, ui.icon]] = []

    with primitives.row(align="center", gap="sm", wrap=True):
        trigger_cls = (
            f"{LayoutClass.MODE_TRIGGER} {current_color}"
            if current_color
            else LayoutClass.MODE_TRIGGER
        )
        trigger = ui.element("button").props("type=button").classes(trigger_cls)
        if tooltip:
            trigger.tooltip(tooltip)

        with trigger:
            trigger_icon = primitives.icon(current.icon, size="15px")
            trigger_label = ui.label(current.label)
            primitives.icon("expand_more", size="15px")

            menu = ui.menu().props(
                'anchor="bottom left" self="top left" :offset="[0, 4]"'
            )

        inline_desc = ui.label(current.description).classes(
            LayoutClass.MODE_INLINE_DESC
        )

    def _select(chosen: ContextModeOption) -> None:
        nonlocal active_value, current_color
        if chosen.value == active_value:
            menu.close()
            return
        on_select(chosen)
        if trigger.is_deleted:
            return
        active_value = chosen.value
        new_color = mode_color_class(chosen.value)
        if new_color != current_color:
            if current_color:
                trigger.classes(remove=current_color)
            if new_color:
                trigger.classes(add=new_color)
            current_color = new_color
        primitives.set_icon_name(trigger_icon, chosen.icon)
        trigger_label.set_text(chosen.label)
        inline_desc.set_text(chosen.description)
        for opt_val, row_el, check_icon in option_widgets:
            is_active = opt_val == chosen.value
            if is_active:
                row_el.classes(add=LayoutClass.MODE_OPTION_ACTIVE)
            else:
                row_el.classes(remove=LayoutClass.MODE_OPTION_ACTIVE)
            row_el.props(f"aria-checked={'true' if is_active else 'false'}")
            _set_check_visible(check_icon, is_active)
        menu.close()

    with menu, ui.column().classes(LayoutClass.MODE_MENU_CARD):
        for opt in options:
            is_active = opt.value == active_value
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
            row_el.on("click", lambda _, chosen=opt: _select(chosen))
            row_el.on("keydown.enter.prevent", lambda _, chosen=opt: _select(chosen))
            row_el.on("keydown.space.prevent", lambda _, chosen=opt: _select(chosen))
            option_widgets.append((opt.value, row_el, check_icon))
