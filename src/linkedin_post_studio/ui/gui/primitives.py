from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from nicegui import ui

from linkedin_post_studio.ui.gui.formatting import render_formatted_body_html
from linkedin_post_studio.ui.gui.helpers import NotifyTone, build_notify_options
from linkedin_post_studio.ui.gui.styles import LayoutClass, Props, ThemeColor

Justify = Literal["start", "between", "end"]
Align = Literal["center", "start", "baseline"]
Gap = Literal["xs", "sm", "md", "lg"]
TextTone = Literal[
    "body",
    "muted",
    "mono",
    "date",
    "tags",
    "error",
    "empty",
    "prose",
    "preview",
    "preview_wrap",
]
ButtonVariant = Literal["primary", "secondary", "positive", "outline", "flat", "danger"]
PillTone = Literal["neutral", "published", "draft", "words", "ready", "warning"]

_JUSTIFY_MAP: dict[Justify, str] = {
    "start": "justify-start",
    "between": "justify-between",
    "end": "justify-end",
}
_ALIGN_MAP: dict[Align, str] = {
    "center": "items-center",
    "start": "items-start",
    "baseline": "items-baseline",
}
_TONE_MAP: dict[TextTone, str] = {
    "body": LayoutClass.TEXT_BODY,
    "muted": LayoutClass.TEXT_MUTED,
    "mono": LayoutClass.TEXT_MONO,
    "date": LayoutClass.TEXT_DATE,
    "tags": LayoutClass.TEXT_TAGS,
    "error": LayoutClass.TEXT_ERROR,
    "empty": LayoutClass.TEXT_EMPTY,
    "prose": LayoutClass.TEXT_PROSE,
    "preview": LayoutClass.TEXT_PREVIEW,
    "preview_wrap": LayoutClass.TEXT_PREVIEW_WRAP,
}
_PILL_MAP: dict[PillTone, str] = {
    "neutral": "lips-pill",
    "published": "lips-pill lips-pill-published",
    "draft": "lips-pill lips-pill-draft",
    "words": "lips-pill lips-pill-words",
    "ready": LayoutClass.PILL_READY,
    "warning": LayoutClass.PILL_WARNING,
}


def row(
    *,
    justify: Justify = "start",
    align: Align = "center",
    gap: Gap = "sm",
    wrap: bool = False,
    full_width: bool = True,
    no_wrap: bool = False,
    shrink: bool = False,
) -> ui.row:
    parts = [
        _ALIGN_MAP[align],
        _JUSTIFY_MAP[justify],
        LayoutClass.GAP_CLASSES[gap],
    ]
    if full_width:
        parts.append(LayoutClass.FULL_WIDTH)
    if wrap:
        parts.append(LayoutClass.FLEX_WRAP)
    if no_wrap:
        parts.append(LayoutClass.FLEX_NOWRAP)
    if shrink:
        parts.append(LayoutClass.SHRINK_0)
    return ui.row().classes(" ".join(parts))


def column(
    *,
    gap: Gap = "sm",
    full_width: bool = True,
    grow: bool = False,
    scroll: bool = False,
) -> ui.column:
    if scroll:
        return ui.column().classes(LayoutClass.SCROLL_COLUMN)
    parts = [LayoutClass.GAP_CLASSES[gap]]
    if full_width:
        parts.append(LayoutClass.FULL_WIDTH)
    if grow:
        parts.append(LayoutClass.GROW_COL)
    return ui.column().classes(" ".join(parts))


def scroll_box(*, height: str = "lg", fill: bool = False) -> ui.scroll_area:
    key = "fill" if fill else height
    return ui.scroll_area().classes(
        LayoutClass.SCROLL_HEIGHTS.get(key, LayoutClass.SCROLL_HEIGHTS["lg"])
    )


def heading(value: str, *, level: int = 1) -> ui.label:
    cls = LayoutClass.TEXT_HEADING_1 if level == 1 else LayoutClass.TEXT_HEADING_2
    return ui.label(value).classes(cls)


def text(
    value: str = "",
    *,
    tone: TextTone = "body",
    grow: bool = False,
    shrink: bool = False,
    clickable: bool = False,
    break_all: bool = False,
) -> ui.label:
    parts = [_TONE_MAP[tone]]
    if grow:
        parts.append(LayoutClass.GROW_FLEX)
    if shrink:
        parts.append(LayoutClass.SHRINK_0)
    if clickable:
        parts.append(LayoutClass.CLICKABLE_PRIMARY)
    if break_all:
        parts.append(LayoutClass.BREAK_ALL)
    return ui.label(value).classes(" ".join(parts))


def icon(
    name: str,
    *,
    size: str | None = None,
    color: str | None = None,
) -> ui.icon:
    return ui.icon(name, size=size, color=color)


def separator() -> ui.separator:
    return ui.separator()


def pill(value: str = "", *, tone: PillTone = "neutral") -> ui.label:
    return ui.label(value).classes(_PILL_MAP[tone])


def formatted_text(
    value: str = "",
    *,
    tone: TextTone = "prose",
) -> ui.html:
    return ui.html(render_formatted_body_html(value), sanitize=False).classes(
        _TONE_MAP[tone]
    )


def set_formatted_text(element: ui.html, value: str) -> None:
    element.set_content(render_formatted_body_html(value))


_BUTTON_COLOR_MAP: dict[ButtonVariant, str | None] = {
    "primary": None,
    "secondary": ThemeColor.SECONDARY,
    "positive": None,
    "outline": None,
    "flat": None,
    "danger": ThemeColor.NEGATIVE,
}
_SOFT_BUTTON_CLASS_MAP: dict[ButtonVariant, str] = {
    "primary": LayoutClass.BTN_SOFT,
    "positive": LayoutClass.BTN_SOFT_POSITIVE,
}


def _build_button_props(
    variant: ButtonVariant,
    *,
    has_custom_color: bool,
    dense: bool,
    unelevated: bool,
    size: str | None,
) -> str:
    props: list[str] = [Props.NO_CAPS]
    if dense:
        props.append(Props.DENSE)
    if variant == "outline":
        props.append(Props.OUTLINE)
    elif variant == "flat" or (
        variant in _SOFT_BUTTON_CLASS_MAP and not has_custom_color
    ):
        props.append(Props.FLAT)
    if unelevated and variant not in ("flat", "outline"):
        props.append(Props.UNELEVATED)
    if size:
        props.append(f"size={size}")
    return " ".join(props)


def button(
    label: str = "",
    *,
    icon: str | None = None,
    variant: ButtonVariant = "primary",
    color: str | None = None,
    size: str | None = "sm",
    dense: bool = True,
    unelevated: bool = True,
    on_click: Callable[..., Any] | None = None,
    tooltip: str | None = None,
) -> ui.button:
    resolved_color = color if color is not None else _BUTTON_COLOR_MAP[variant]
    btn = ui.button(label, icon=icon, color=resolved_color, on_click=on_click)
    btn.props(
        _build_button_props(
            variant,
            has_custom_color=color is not None,
            dense=dense,
            unelevated=unelevated,
            size=size,
        )
    )
    classes: list[str] = []
    if color is None and variant in _SOFT_BUTTON_CLASS_MAP:
        classes.append(_SOFT_BUTTON_CLASS_MAP[variant])
    if classes:
        btn.classes(" ".join(classes))
    if tooltip:
        btn.tooltip(tooltip)
    return btn


def icon_button(
    icon: str,
    *,
    color: str = ThemeColor.MUTED,
    size: str = "sm",
    on_click: Callable[..., Any] | None = None,
    tooltip: str | None = None,
    shrink: bool = False,
) -> ui.button:
    btn = ui.button("", icon=icon, on_click=on_click).props(
        f"{Props.FLAT_DENSE} {Props.ROUND} size={size} color={color}"
    )
    if tooltip:
        btn.tooltip(tooltip)
    if shrink:
        btn.classes(LayoutClass.SHRINK_0)
    return btn


def set_button_icon(btn: ui.button, icon: str) -> None:
    btn.props(f"icon={icon}")


def set_button_color(btn: ui.button, color: str) -> None:
    btn.props(f"color={color}")


def badge(
    value: str = "",
    *,
    color: str = ThemeColor.MUTED,
    clickable: bool = False,
    shrink: bool = False,
) -> ui.badge:
    b = ui.badge(value, color=color)
    parts: list[str] = []
    if clickable:
        parts.append(LayoutClass.CURSOR_POINTER)
    if shrink:
        parts.append(LayoutClass.SHRINK_0)
    if parts:
        b.classes(" ".join(parts))
    return b


def set_badge_color(badge_widget: ui.badge, color: str) -> None:
    badge_widget.props(f"color={color}")


def text_input(
    label: str = "",
    *,
    value: str = "",
    placeholder: str = "",
    clearable: bool = True,
    grow: bool = False,
    password: bool = False,
    password_toggle_button: bool = False,
    disabled: bool = False,
) -> ui.input:
    props = [Props.OUTLINED_DENSE]
    if clearable:
        props.append(Props.CLEARABLE)
    cls = LayoutClass.GROW_COL if grow else LayoutClass.FULL_WIDTH
    inp = (
        ui.input(
            label=label,
            placeholder=placeholder,
            value=value,
            password=password,
            password_toggle_button=password_toggle_button,
        )
        .props(" ".join(props))
        .classes(cls)
    )
    if disabled:
        inp.disable()
    return inp


def date_input(
    label: str = "",
    *,
    value: str = "",
    clearable: bool = True,
) -> ui.input:
    props = [Props.OUTLINED_DENSE, Props.STACK_LABEL, Props.TYPE_DATE]
    if clearable:
        props.append(Props.CLEARABLE)
    return (
        ui.input(label=label or None, value=value)
        .props(" ".join(props))
        .classes(LayoutClass.FULL_WIDTH)
    )


def textarea(
    label: str = "",
    *,
    placeholder: str = "",
    value: str = "",
    rows: int | None = None,
    autogrow: bool = False,
    fill: bool = False,
    height: str | None = None,
) -> ui.textarea:
    props = [Props.OUTLINED, Props.DENSE]
    if rows is not None:
        props.append(f"rows={rows}")
    if autogrow:
        props.append(Props.AUTOGROW)
    if height is not None:
        cls = LayoutClass.EDITOR_HEIGHTS.get(height, LayoutClass.EDITOR_HEIGHTS["md"])
    elif fill:
        cls = LayoutClass.FILL_TEXTAREA
    else:
        cls = LayoutClass.FULL_WIDTH
    return (
        ui.textarea(label=label or None, placeholder=placeholder, value=value)
        .props(" ".join(props))
        .classes(cls)
    )


def select_input(
    options: list[str] | dict[str, str],
    *,
    label: str = "",
    value: Any = None,
    multiple: bool = False,
    use_chips: bool = False,
    clearable: bool = False,
    with_input: bool = False,
    new_value_mode: Literal["add", "add-unique", "toggle"] | None = None,
    width: str = "auto",
    compact: bool = False,
    disabled: bool = False,
    tooltip: str | None = None,
) -> ui.select:
    props = [Props.OUTLINED_DENSE]
    if use_chips:
        props.append(Props.USE_CHIPS)
    if clearable:
        props.append(Props.CLEARABLE)
    if compact:
        props.append(Props.OPTIONS_DENSE)
    sel = ui.select(
        options=options,
        value=value,
        multiple=multiple,
        label=label or None,
        with_input=with_input,
        new_value_mode=new_value_mode,
    )
    sel.props(" ".join(props))
    classes: list[str] = []
    width_cls = LayoutClass.SELECT_WIDTHS.get(width, "")
    if width_cls:
        classes.append(width_cls)
    if compact:
        classes.append(LayoutClass.SELECT_COMPACT)
    if classes:
        sel.classes(" ".join(classes))
    if disabled:
        sel.disable()
    if tooltip:
        sel.tooltip(tooltip)
    return sel


def number_input(
    label: str,
    *,
    value: float | int | None,
    min_val: float | int | None = None,
    max_val: float | int | None = None,
    step: float | int | None = None,
    width: str = "sm",
    disabled: bool = False,
) -> ui.number:
    cls = LayoutClass.NUMBER_WIDTHS.get(width, LayoutClass.NUMBER_WIDTHS["sm"])
    num = (
        ui.number(label, value=value, min=min_val, max=max_val, step=step)
        .props(Props.OUTLINED_DENSE)
        .classes(cls)
    )
    if disabled:
        num.disable()
    return num


def csv_upload(label: str = "Choose Shares.csv") -> ui.upload:
    return ui.upload(auto_upload=True, max_files=1).props(
        f"{Props.CSV_UPLOAD} label='{label}'"
    )


def checkbox(
    text: str = "",
    *,
    value: bool = False,
    compact: bool = False,
    disabled: bool = False,
) -> ui.checkbox:
    cb = ui.checkbox(text=text, value=value).props(Props.DENSE)
    if compact:
        cb.classes(LayoutClass.CHECKBOX_COMPACT)
    if disabled:
        cb.disable()
    return cb


def filter_section_label(value: str) -> ui.label:
    return ui.label(value).classes(LayoutClass.FILTER_SECTION_LABEL)


def filter_checkbox_group() -> ui.element:
    return ui.element("div").classes(LayoutClass.FILTER_CHECKBOX_GROUP)


def filter_date_grid() -> ui.element:
    return ui.element("div").classes(LayoutClass.FILTER_DATE_GRID)


def toggle_group(options: dict[str, str], *, value: str) -> ui.toggle:
    return (
        ui.toggle(options, value=value)
        .props(Props.TOGGLE_SOFT)
        .classes(LayoutClass.TOGGLE_SOFT)
    )


def hashtag_scroll_column() -> ui.column:
    return ui.column().classes(LayoutClass.HASHTAG_SCROLL_LIST)


def post_cell(col: Literal["words", "date", "status"]) -> ui.element:
    cls_map = {
        "words": LayoutClass.POST_COL_WORDS,
        "date": LayoutClass.POST_COL_DATE,
        "status": LayoutClass.POST_COL_STATUS,
    }
    return ui.element("div").classes(cls_map[col])


def table_header_row() -> ui.element:
    return ui.element("div").classes(LayoutClass.TABLE_HEADER)


def table_header_label(value: str, *, grow: bool = False) -> ui.label:
    cls = (
        f"{LayoutClass.TABLE_HEADER_LABEL} {LayoutClass.GROW_COL}"
        if grow
        else LayoutClass.TABLE_HEADER_LABEL
    )
    return ui.label(value).classes(cls)


def table_sort_trigger(
    label: str,
    *,
    tooltip: str | None = None,
    on_click: Callable[..., Any],
) -> tuple[ui.element, ui.icon]:
    trigger = ui.element("div").classes(LayoutClass.TABLE_SORT_TRIGGER)
    if tooltip:
        trigger.tooltip(tooltip)
    trigger.on("click", on_click)
    with trigger:
        ui.label(label)
        sort_icon = icon("unfold_more", size="14px")
    return trigger, sort_icon


def set_icon_name(icon_widget: ui.icon, name: str) -> None:
    icon_widget.set_name(name)


def expansion(*, grow: bool = False) -> ui.expansion:
    exp = ui.expansion().props(Props.DENSE)
    if grow:
        exp.classes(LayoutClass.EXPANSION_GROW)
    return exp


def cluster_grid() -> ui.element:
    return ui.element("div").classes(LayoutClass.CLUSTER_GRID)


def cluster_card(*, tooltip: str | None = None) -> ui.element:
    card = ui.element("div").classes(LayoutClass.CLUSTER_CARD)
    if tooltip:
        card.tooltip(tooltip)
    return card


def cluster_circle(
    count: int,
    *,
    size_tier: Literal["sm", "md", "lg"] = "md",
) -> ui.element:
    base_cls = LayoutClass.CLUSTER_CIRCLE
    size_cls = LayoutClass.CLUSTER_SIZES[size_tier]
    circle = ui.element("div").classes(f"{base_cls} {size_cls}")
    with circle:
        ui.label(str(count))
    return circle


def cluster_label(value: str) -> ui.label:
    return ui.label(value).classes(LayoutClass.CLUSTER_LABEL)


def notify(
    message: str,
    *,
    type: NotifyTone | None = None,
    timeout: int | None = None,
    close_button: bool | str = "×",
    **kwargs: Any,
) -> None:
    """Display a non-invasive, dismissible top-left notification."""
    options = build_notify_options(
        type=type,
        timeout=timeout,
        close_button=close_button,
        **kwargs,
    )
    ui.notify(message, **options)


def notify_in(container: ui.element, message: str, **kwargs: Any) -> None:
    """Safely display a notification bound to a surviving container slot after awaits."""
    if container.is_deleted:
        return
    with container:
        notify(message, **kwargs)


def copy_to_clipboard(text: str) -> None:
    """Copy non-empty text to the clipboard with consistent toast feedback."""
    if not text.strip():
        notify("Nothing to copy.", type="warning")
        return
    ui.clipboard.write(text)
    notify("Copied to clipboard.", type="positive")
