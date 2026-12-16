from __future__ import annotations

from pathlib import Path

COLOR_PRIMARY = "#6B7FA6"
COLOR_SECONDARY = "#5E9B92"
COLOR_ACCENT = "#7C93B8"
COLOR_POSITIVE = "#6FA38D"
COLOR_WARNING = "#C9A56B"
COLOR_NEGATIVE = "#C47D82"


class ThemeColor:
    """Semantic Quasar theme color names used across GUI widgets."""

    PRIMARY = "primary"
    SECONDARY = "secondary"
    POSITIVE = "positive"
    WARNING = "warning"
    NEGATIVE = "negative"
    MUTED = "grey-7"
    SUBTLE = "grey-6"
    NEUTRAL_BADGE = "blue-grey"


GLOBAL_CSS: str = Path(__file__).with_name("theme.css").read_text(encoding="utf-8")


class Props:
    DENSE = "dense"
    ROUND = "round"
    NO_CAPS = "no-caps"
    FLAT = "flat"
    OUTLINE = "outline"
    OUTLINED = "outlined"
    UNELEVATED = "unelevated"
    CLEARABLE = "clearable"
    STACK_LABEL = "stack-label"
    TYPE_DATE = "type=date"
    AUTOGROW = "autogrow"
    USE_CHIPS = "use-chips"
    OPTIONS_DENSE = "options-dense"
    FLAT_DENSE = "flat dense"
    OUTLINED_DENSE = "outlined dense"
    OUTLINE_DENSE = "outline dense"
    TABS_HEADER = "dense no-caps active-color=primary indicator-color=primary"
    CSV_UPLOAD = "accept=.csv flat bordered"
    TOGGLE_SOFT = "dense unelevated no-caps size=sm"
    MENU_FIT = "fit"
    MENU_NO_FOCUS = "no-focus no-refocus"


class LayoutClass:
    APP_SHELL_COL = "w-full h-screen flex flex-col overflow-hidden gap-0"
    APP_HEADER = "li2p-header w-full shrink-0"
    APP_HEADER_INNER = (
        "w-full max-w-5xl mx-auto px-4 h-12 no-wrap items-center justify-between"
    )
    APP_TITLE = "text-[14px] font-medium tracking-tight whitespace-nowrap"
    APP_TAB_BAR = "h-12"
    APP_TAB_PANELS = (
        "li2p-tab-panels w-full flex-1 min-h-0 bg-transparent q-pa-none overflow-hidden"
    )
    PANEL_FIXED = "w-full h-full px-4 py-2.5 flex flex-col min-h-0 overflow-hidden"

    PAGE_FLUID_FILL = "w-full max-w-5xl mx-auto h-full flex flex-col min-h-0 gap-2"
    SPLIT_EQUAL = "w-full grid grid-cols-1 lg:grid-cols-2 gap-3 flex-1 min-h-0"
    SPLIT_2_3 = "w-full grid grid-cols-1 lg:grid-cols-[5fr_7fr] gap-3 flex-1 min-h-0"

    CARD_MD = "li2p-surface w-full shrink-0 px-3.5 py-2.5 gap-2"
    CARD_SM = "li2p-surface w-full shrink-0 px-3 py-2 gap-1.5"
    CARD_INTERACTIVE = "li2p-row-item w-full shrink-0 px-3 py-1.5 cursor-pointer"
    CARD_FILL = "li2p-surface li2p-card-fill w-full h-full flex-1 min-h-0 px-3.5 py-2.5 overflow-hidden gap-2"
    CARD_COMPACT_ITEM = (
        "li2p-surface w-full shrink-0 px-2.5 py-1.5 gap-1.5 overflow-x-hidden"
    )

    MODAL_WIDTHS: dict[str, str] = {
        "md": "li2p-surface w-full max-w-2xl p-4 gap-2.5 overflow-x-hidden",
        "lg": "li2p-surface w-full max-w-3xl p-4 gap-2.5 overflow-x-hidden",
        "xl": "li2p-surface w-full max-w-5xl p-4 gap-2.5 overflow-x-hidden",
        "studio": "li2p-surface li2p-studio-modal w-full max-w-5xl h-[82vh]",
    }

    BANNER_WARNING = (
        "li2p-banner-warning w-full shrink-0 items-center no-wrap gap-2 px-3 py-2"
    )
    BANNER_TEXT = "text-[12px] flex-1"
    PILL_READY = "li2p-pill li2p-pill-ready"
    PILL_WARNING = "li2p-pill li2p-pill-warning"
    ENV_LOCK_BADGE = "li2p-pill li2p-env-badge shrink-0"
    FIELD_ERROR = "text-[11.5px] text-negative leading-snug"
    CONFIG_CONTAINER = "max-w-3xl mx-auto w-full h-full flex flex-col min-h-0 gap-2.5"
    CONFIG_EXPANSION = "li2p-surface w-full shrink-0"
    CONFIG_GRID_2 = "w-full grid grid-cols-1 sm:grid-cols-2 gap-3"
    CONFIG_GRID_3 = "w-full grid grid-cols-1 sm:grid-cols-3 gap-3"
    WARNING_EXPANSION = "li2p-warn-box w-full"
    SEARCH_PANEL = "li2p-subtle-box w-full p-2 gap-1"
    INFO_CALLOUT = "li2p-subtle-box w-full p-3 gap-1.5"
    LINK = "li2p-link"
    SEARCH_BOX = "w-full max-h-52 overflow-y-auto gap-1 pr-1"

    KV_TITLE = "text-[11px] font-semibold uppercase tracking-wider text-primary mb-0.5"
    KV_ROW = "li2p-kv-row w-full items-baseline justify-between gap-2 py-1"
    KV_KEY = "li2p-text-mono shrink-0"
    KV_VAL = "li2p-text-body font-medium text-right break-all"
    KV_VAL_MONO = "li2p-text-mono text-right break-all"

    SCROLL_HEIGHTS: dict[str, str] = {
        "sm": "w-full h-64 min-h-40 li2p-subtle-box p-2.5 overflow-x-hidden",
        "md": "w-full h-72 min-h-48 li2p-subtle-box p-2.5 overflow-x-hidden",
        "lg": "w-full flex-1 min-h-0 li2p-subtle-box p-2.5 overflow-x-hidden",
        "xl": "w-full h-[64vh] min-h-72 li2p-subtle-box p-2.5 overflow-x-hidden",
        "fill": "w-full flex-1 min-h-0 overflow-x-hidden",
    }
    SCROLL_COLUMN = (
        "w-full flex-1 min-h-0 overflow-y-auto overflow-x-hidden gap-1.5 pr-1"
    )

    TEXT_HEADING_1 = "li2p-heading-1"
    TEXT_HEADING_2 = "li2p-heading-2"
    TEXT_BODY = "li2p-text-body"
    TEXT_MUTED = "li2p-text-muted"
    TEXT_MONO = "li2p-text-mono"
    TEXT_DATE = "li2p-text-date"
    TEXT_TAGS = "text-[12px] text-primary whitespace-normal break-words"
    TEXT_ERROR = "text-[12px] text-negative"
    TEXT_EMPTY = "li2p-text-muted text-center w-full py-8"
    TEXT_PROSE = "li2p-text-prose whitespace-pre-line break-words"
    TEXT_PREVIEW = "li2p-text-preview truncate"
    TEXT_PREVIEW_WRAP = "li2p-text-preview whitespace-normal overflow-visible"
    TOML_EDITOR = "w-full flex-1 min-h-0 li2p-toml-editor"
    FILL_TEXTAREA = "w-full flex-1 min-h-0 li2p-fill-textarea"
    EDITOR_HEIGHTS: dict[str, str] = {
        "sm": "w-full h-64 min-h-40 li2p-fill-textarea",
        "md": "w-full h-72 min-h-48 li2p-fill-textarea",
        "lg": "w-full h-80 min-h-56 li2p-fill-textarea",
        "xl": "w-full h-[64vh] min-h-72 li2p-fill-textarea",
    }
    CHECKBOX_COMPACT = "shrink-0 mt-0.5"
    EXPANSION_GROW = "col min-w-[200px]"

    GAP_CLASSES: dict[str, str] = {
        "xs": "gap-1",
        "sm": "gap-1.5",
        "md": "gap-2.5",
        "lg": "gap-3.5",
    }
    SELECT_COMPACT = "li2p-select-compact"
    SELECT_WIDTHS: dict[str, str] = {
        "auto": "",
        "xs": "w-28 shrink-0",
        "sm": "w-32 shrink-0",
        "md": "w-40 shrink-0",
        "lg": "w-52 shrink-0",
        "col": "min-w-36 col",
        "grow": "flex-1 min-w-0",
        "full": "w-full",
    }
    CLUSTER_GRID = (
        "w-full flex flex-wrap items-center justify-center content-center gap-5 py-4"
    )
    CLUSTER_CARD = "li2p-cluster-card"
    CLUSTER_CIRCLE = "li2p-cluster-circle"
    CLUSTER_CIRCLE_ACTIVE = "li2p-cluster-circle li2p-cluster-circle-active"
    CLUSTER_SIZES: dict[str, str] = {
        "sm": "li2p-cluster-sm",
        "md": "li2p-cluster-md",
        "lg": "li2p-cluster-lg",
    }
    CLUSTER_LABEL = "li2p-cluster-label"
    ACCENT_MANUAL = "li2p-accent-manual"
    ACCENT_SUGGESTED = "li2p-accent-suggested"
    FULL_WIDTH = "w-full"
    FLEX_WRAP = "flex-wrap"
    FLEX_NOWRAP = "flex-nowrap"
    SHRINK_0 = "shrink-0"
    GROW_COL = "col min-w-0"
    GROW_FLEX = "flex-1 min-w-0"
    CLICKABLE_PRIMARY = "cursor-pointer hover:text-primary"
    CURSOR_POINTER = "cursor-pointer"
    BREAK_ALL = "break-all"
    BTN_SOFT = "li2p-btn-soft"
    BTN_SOFT_POSITIVE = "li2p-btn-soft-positive"
    BTN_HOVER = "li2p-hover-btn"
    MODAL_HEADER_LEFT = "items-center gap-2 min-w-0"
    TOGGLE_SOFT = "li2p-btn-soft"
    FILTER_MENU_CARD = "li2p-surface w-80 max-w-[92vw] p-3.5 gap-3"
    FILTER_MENU_SM = "li2p-surface w-64 max-w-[90vw] p-3 gap-2.5"
    FILTER_MENU_DROPDOWN = "li2p-surface w-72 max-w-[92vw] p-2.5 gap-2"
    FILTER_SECTION_LABEL = "li2p-section-label"
    FILTER_CHECKBOX_GROUP = "w-full flex flex-wrap gap-x-3 gap-y-1"
    FILTER_DATE_GRID = "w-full grid grid-cols-2 gap-2"
    HASHTAG_SCROLL_LIST = "li2p-hashtag-scroll w-full gap-1 pr-1"
    TABLE_HEADER = "li2p-table-header w-full px-3 py-1.5 shrink-0"
    TABLE_HEADER_LABEL = "li2p-section-label"
    TABLE_SORT_TRIGGER = (
        "li2p-table-sort li2p-section-label inline-flex items-center gap-0.5"
    )
    POST_COL_SELECT = "w-6 flex justify-center shrink-0"
    POST_COL_WORDS = "w-16 flex items-center justify-end gap-0.5 shrink-0"
    POST_COL_DATE = "w-28 flex items-center justify-end gap-0.5 shrink-0"
    POST_COL_STATUS = "w-32 flex items-center justify-end gap-0.5 shrink-0"
    NUMBER_WIDTHS: dict[str, str] = {
        "xs": "w-24 shrink-0",
        "sm": "w-28 shrink-0",
        "md": "w-32 shrink-0",
        "full": "w-full",
    }

    STUDIO_HEADER = "li2p-studio-header w-full px-4 py-3 shrink-0"
    STUDIO_BODY = (
        "w-full flex-1 min-h-0 flex flex-col md:flex-row flex-nowrap "
        "items-stretch gap-0 overflow-hidden"
    )
    STUDIO_RAIL = (
        "li2p-studio-rail w-full md:w-56 shrink-0 flex flex-row md:flex-col "
        "flex-nowrap gap-1 p-2.5 overflow-x-auto md:overflow-x-hidden md:overflow-y-auto"
    )
    STUDIO_PANE = (
        "w-full md:w-auto flex-1 min-w-0 min-h-0 flex flex-col flex-nowrap "
        "overflow-hidden p-4 gap-3"
    )
    STUDIO_ROLE_PANE = (
        "w-full flex-1 min-h-0 flex flex-col flex-nowrap gap-3 overflow-hidden"
    )
    STUDIO_NAV_ITEM = "li2p-studio-nav-item shrink-0 md:w-full"
    STUDIO_NAV_ACTIVE = "li2p-studio-nav-active"
    STUDIO_LIST_SCROLL = (
        "w-full flex-1 min-h-0 overflow-y-auto overflow-x-hidden flex flex-col "
        "flex-nowrap gap-2 pr-1"
    )
    STUDIO_EMPTY_BOX = (
        "li2p-studio-empty w-full px-5 py-8 flex flex-col items-center "
        "justify-center text-center gap-1.5"
    )
    MODE_TRIGGER = "li2p-mode-trigger shrink-0"
    MODE_MENU_CARD = "li2p-surface w-80 max-w-[92vw] p-1.5 gap-0.5"
    MODE_OPTION_ROW = "li2p-mode-option"
    MODE_OPTION_ACTIVE = "li2p-mode-option-active"
    MODE_OPTION_DESC = "li2p-text-muted leading-snug"
    MODE_INLINE_DESC = "li2p-text-muted leading-snug flex-1 basis-44 min-w-0"
    CARD_UNCHECKED = "li2p-card-unchecked"
    CARD_FOOTER_INDENT = "w-full pl-[26px]"
    AREA_PILL = "li2p-area-pill shrink-0"
    TOPIC_PILL = "li2p-topic-pill shrink-0"
    TOPIC_AREA_BTN = "li2p-topic-area-btn shrink-0"
    TREND_CARD_SELECTED = "li2p-trend-card-selected"
    ANGLE_BOX = "li2p-angle-box w-full flex flex-col gap-1"
    CTX_TRIGGER = "li2p-ctx-trigger shrink-0"
    CTX_TRIGGER_ACTIVE = "li2p-ctx-trigger-active"


_AREA_COLOR_MAP: dict[str, str] = {
    "": "li2p-area-auto",
    "auto": "li2p-area-auto",
    "other": "li2p-area-auto",
    "business & finance": "li2p-area-business",
    "technology": "li2p-area-tech",
    "politics": "li2p-area-politics",
    "science": "li2p-area-science",
    "sports": "li2p-area-sports",
    "culture & lifestyle": "li2p-area-culture",
}
_CUSTOM_AREA_PALETTE: tuple[str, ...] = (
    "li2p-area-tech",
    "li2p-area-business",
    "li2p-area-science",
    "li2p-area-culture",
    "li2p-area-politics",
    "li2p-area-sports",
)


def area_color_class(category: str) -> str:
    """Return the CSS area-color modifier class for a curated, Auto, or custom area."""
    key = category.strip().casefold()
    if key in _AREA_COLOR_MAP:
        return _AREA_COLOR_MAP[key]
    idx = sum(ord(ch) for ch in key) % len(_CUSTOM_AREA_PALETTE)
    return _CUSTOM_AREA_PALETTE[idx]
