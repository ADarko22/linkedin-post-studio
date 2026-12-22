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
LOGO_PATH: Path = Path(__file__).parent / "assets" / "logo.png"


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
    TABS_HEADER = "dense no-caps active-color=primary indicator-color=primary"
    CSV_UPLOAD = "accept=.csv flat bordered"
    TOGGLE_SOFT = "dense unelevated no-caps size=sm"
    MENU_FIT = "fit"
    MENU_NO_FOCUS = "no-focus no-refocus"


class LayoutClass:
    APP_SHELL_COL = "w-full h-screen flex flex-col overflow-hidden gap-0"
    APP_HEADER = "lips-header w-full shrink-0"
    APP_HEADER_INNER = (
        "w-full max-w-5xl mx-auto px-4 h-12 no-wrap items-center justify-between"
    )
    APP_LOGO = "w-6 h-6 rounded-md shrink-0"
    APP_TITLE = "text-[14px] font-medium tracking-tight whitespace-nowrap"
    APP_TAB_BAR = "h-12"
    APP_TAB_PANELS = (
        "lips-tab-panels w-full flex-1 min-h-0 bg-transparent q-pa-none overflow-hidden"
    )
    PANEL_FIXED = "w-full h-full px-4 py-2.5 flex flex-col min-h-0 overflow-hidden"

    PAGE_FLUID_FILL = "w-full max-w-5xl mx-auto h-full flex flex-col min-h-0 gap-2"
    SPLIT_EQUAL = "w-full grid grid-cols-1 lg:grid-cols-2 gap-3 flex-1 min-h-0"
    SPLIT_2_3 = "w-full grid grid-cols-1 lg:grid-cols-[5fr_7fr] gap-3 flex-1 min-h-0"

    CARD_MD = "lips-surface w-full shrink-0 px-3.5 py-2.5 gap-2"
    CARD_SM = "lips-surface w-full shrink-0 px-3 py-2 gap-1.5"
    CARD_INTERACTIVE = "lips-row-item w-full shrink-0 px-3 py-1.5 cursor-pointer"
    CARD_FILL = "lips-surface lips-card-fill w-full h-full flex-1 min-h-0 px-3.5 py-2.5 overflow-hidden gap-2"
    CARD_COMPACT_ITEM = (
        "lips-surface w-full shrink-0 px-2.5 py-1.5 gap-1.5 overflow-x-hidden"
    )

    MODAL_WIDTHS: dict[str, str] = {
        "md": "lips-surface w-full max-w-2xl p-4 gap-2.5 overflow-x-hidden",
        "lg": "lips-surface w-full max-w-3xl p-4 gap-2.5 overflow-x-hidden",
        "xl": "lips-surface w-full max-w-5xl p-4 gap-2.5 overflow-x-hidden",
        "studio": "lips-surface lips-studio-modal w-full max-w-5xl h-[82vh]",
    }

    BANNER_WARNING = (
        "lips-banner-warning w-full shrink-0 items-center no-wrap gap-2 px-3 py-2"
    )
    BANNER_TEXT = "text-[12px] flex-1"
    PILL_READY = "lips-pill lips-pill-ready"
    PILL_WARNING = "lips-pill lips-pill-warning"
    ENV_LOCK_BADGE = "lips-pill lips-env-badge shrink-0"
    FIELD_ERROR = "text-[11.5px] text-negative leading-snug"
    CONFIG_CONTAINER = "max-w-5xl mx-auto w-full h-full flex flex-col min-h-0 gap-2.5"
    CONFIG_EXPANSION = "lips-surface w-full shrink-0"
    CONFIG_GRID_2 = "w-full grid grid-cols-1 sm:grid-cols-2 gap-3"
    CONFIG_GRID_3 = "w-full grid grid-cols-1 sm:grid-cols-3 gap-3"
    WARNING_EXPANSION = "lips-warn-box w-full"
    SEARCH_PANEL = "lips-subtle-box w-full p-2 gap-1"
    INFO_CALLOUT = "lips-subtle-box w-full p-3 gap-1.5"
    LINK = "lips-link"
    SEARCH_BOX = "w-full max-h-52 overflow-y-auto gap-1 pr-1"

    KV_TITLE = "text-[11px] font-semibold uppercase tracking-wider text-primary mb-0.5"
    KV_ROW = "lips-kv-row w-full items-baseline justify-between gap-2 py-1"
    KV_KEY = "lips-text-mono shrink-0"
    KV_VAL = "lips-text-body font-medium text-right break-all"
    KV_VAL_MONO = "lips-text-mono text-right break-all"

    SCROLL_HEIGHTS: dict[str, str] = {
        "sm": "w-full h-64 min-h-40 lips-subtle-box p-2.5 overflow-x-hidden",
        "md": "w-full h-72 min-h-48 lips-subtle-box p-2.5 overflow-x-hidden",
        "lg": "w-full flex-1 min-h-0 lips-subtle-box p-2.5 overflow-x-hidden",
        "xl": "w-full h-[64vh] min-h-72 lips-subtle-box p-2.5 overflow-x-hidden",
        "fill": "w-full flex-1 min-h-0 overflow-x-hidden",
    }
    SCROLL_COLUMN = (
        "w-full flex-1 min-h-0 overflow-y-auto overflow-x-hidden gap-1.5 pr-1"
    )

    TEXT_HEADING_1 = "lips-heading-1"
    TEXT_HEADING_2 = "lips-heading-2"
    TEXT_BODY = "lips-text-body"
    TEXT_MUTED = "lips-text-muted"
    TEXT_MONO = "lips-text-mono"
    TEXT_DATE = "lips-text-date"
    TEXT_TAGS = "text-[12px] text-primary whitespace-normal break-words"
    TEXT_ERROR = "text-[12px] text-negative"
    TEXT_EMPTY = "lips-text-muted text-center w-full py-8"
    TEXT_PROSE = "lips-text-prose whitespace-pre-line break-words"
    TEXT_PREVIEW = "lips-text-preview truncate"
    TEXT_PREVIEW_WRAP = "lips-text-preview whitespace-normal overflow-visible"
    FILL_TEXTAREA = "w-full flex-1 min-h-0 lips-fill-textarea"
    EDITOR_HEIGHTS: dict[str, str] = {
        "sm": "w-full h-64 min-h-40 lips-fill-textarea",
        "md": "w-full h-72 min-h-48 lips-fill-textarea",
        "lg": "w-full h-80 min-h-56 lips-fill-textarea",
        "xl": "w-full h-[64vh] min-h-72 lips-fill-textarea",
    }
    CHECKBOX_COMPACT = "shrink-0 mt-0.5"
    EXPANSION_GROW = "col min-w-[200px]"

    GAP_CLASSES: dict[str, str] = {
        "xs": "gap-1",
        "sm": "gap-1.5",
        "md": "gap-2.5",
        "lg": "gap-3.5",
    }
    SELECT_COMPACT = "lips-select-compact"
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
    CLUSTER_CARD = "lips-cluster-card"
    CLUSTER_CIRCLE = "lips-cluster-circle"
    CLUSTER_SIZES: dict[str, str] = {
        "sm": "lips-cluster-sm",
        "md": "lips-cluster-md",
        "lg": "lips-cluster-lg",
    }
    CLUSTER_LABEL = "lips-cluster-label"
    ACCENT_MANUAL = "lips-accent-manual"
    ACCENT_SUGGESTED = "lips-accent-suggested"
    FULL_WIDTH = "w-full"
    FLEX_WRAP = "flex-wrap"
    FLEX_NOWRAP = "flex-nowrap"
    SHRINK_0 = "shrink-0"
    GROW_COL = "col min-w-0"
    GROW_FLEX = "flex-1 min-w-0"
    CLICKABLE_PRIMARY = "cursor-pointer hover:text-primary"
    CURSOR_POINTER = "cursor-pointer"
    BREAK_ALL = "break-all"
    BTN_SOFT = "lips-btn-soft"
    BTN_SOFT_POSITIVE = "lips-btn-soft-positive"
    BTN_AI = "lips-btn-ai"
    MODAL_HEADER_LEFT = "items-center gap-2 min-w-0"
    TOGGLE_SOFT = "lips-btn-soft"
    FILTER_MENU_CARD = "lips-surface w-80 max-w-[92vw] p-3.5 gap-3"
    FILTER_MENU_SM = "lips-surface w-64 max-w-[90vw] p-3 gap-2.5"
    FILTER_MENU_DROPDOWN = "lips-surface w-72 max-w-[92vw] p-2.5 gap-2"
    FILTER_SECTION_LABEL = "lips-section-label"
    FILTER_CHECKBOX_GROUP = "w-full flex flex-wrap gap-x-3 gap-y-1"
    FILTER_DATE_GRID = "w-full grid grid-cols-2 gap-2"
    HASHTAG_SCROLL_LIST = "lips-hashtag-scroll w-full gap-1 pr-1"
    TABLE_HEADER = "lips-table-header w-full px-3 py-1.5 shrink-0"
    TABLE_HEADER_LABEL = "lips-section-label"
    TABLE_SORT_TRIGGER = (
        "lips-table-sort lips-section-label inline-flex items-center gap-0.5"
    )
    POST_COL_WORDS = "w-16 flex items-center justify-end gap-0.5 shrink-0"
    POST_COL_DATE = "w-28 flex items-center justify-end gap-0.5 shrink-0"
    POST_COL_STATUS = "w-32 flex items-center justify-end gap-0.5 shrink-0"
    NUMBER_WIDTHS: dict[str, str] = {
        "xs": "w-24 shrink-0",
        "sm": "w-28 shrink-0",
        "md": "w-32 shrink-0",
        "full": "w-full",
    }

    STUDIO_HEADER = "lips-studio-header w-full px-4 py-3 shrink-0"
    STUDIO_BODY = (
        "w-full flex-1 min-h-0 flex flex-col md:flex-row flex-nowrap "
        "items-stretch gap-0 overflow-hidden"
    )
    STUDIO_RAIL = (
        "lips-studio-rail w-full md:w-56 shrink-0 flex flex-row md:flex-col "
        "flex-nowrap gap-1 p-2.5 overflow-x-auto md:overflow-x-hidden md:overflow-y-auto"
    )
    STUDIO_PANE = (
        "w-full md:w-auto flex-1 min-w-0 min-h-0 flex flex-col flex-nowrap "
        "overflow-hidden p-4 gap-3"
    )
    STUDIO_ROLE_PANE = (
        "w-full flex-1 min-h-0 flex flex-col flex-nowrap gap-3 overflow-hidden"
    )
    STUDIO_NAV_ITEM = "lips-studio-nav-item shrink-0 md:w-full"
    STUDIO_NAV_ACTIVE = "lips-studio-nav-active"
    STUDIO_LIST_SCROLL = (
        "w-full flex-1 min-h-0 overflow-y-auto overflow-x-hidden flex flex-col "
        "flex-nowrap gap-2 pr-1"
    )
    STUDIO_EMPTY_BOX = (
        "lips-studio-empty w-full px-5 py-8 flex flex-col items-center "
        "justify-center text-center gap-1.5"
    )
    MODE_TRIGGER = "lips-mode-trigger shrink-0"
    MODE_MENU_CARD = "lips-surface w-80 max-w-[92vw] p-1.5 gap-0.5"
    MODE_OPTION_ROW = "lips-mode-option"
    MODE_OPTION_ACTIVE = "lips-mode-option-active"
    MODE_OPTION_DESC = "lips-text-muted leading-snug"
    MODE_INLINE_DESC = "lips-text-muted leading-snug flex-1 basis-44 min-w-0"
    CARD_UNCHECKED = "lips-card-unchecked"
    CARD_FOOTER_INDENT = "w-full pl-[26px]"
    AREA_PILL = "lips-area-pill shrink-0"
    TOPIC_PILL = "lips-topic-pill shrink-0"
    TOPIC_AREA_BTN = "lips-topic-area-btn shrink-0"
    TREND_CARD_SELECTED = "lips-trend-card-selected"
    ANGLE_BOX = "lips-angle-box w-full flex flex-col gap-1.5"
    BRIEF_LEAD = "lips-brief-lead"
    BRIEF_TAKEAWAYS = "lips-brief-takeaways w-full flex flex-col gap-2"
    BRIEF_SOURCE_ROW = "lips-brief-source-row w-full"
    AI_ACTIVITY_BAR = "lips-ai-activity-bar shrink-0"
    ELAPSED_PILL = "lips-elapsed-pill shrink-0"
    HEADER_ACTIVITY = "lips-header-activity shrink-0"
    CTX_TRIGGER = "lips-ctx-trigger shrink-0"
    CTX_TRIGGER_ACTIVE = "lips-ctx-trigger-active"


_AREA_COLOR_MAP: dict[str, str] = {
    "": "",
    "auto": "",
    "other": "",
    "business & finance": "lips-area-business",
    "technology": "lips-area-tech",
    "politics": "lips-area-politics",
    "science": "lips-area-science",
    "sports": "lips-area-sports",
    "culture & lifestyle": "lips-area-culture",
}
_CUSTOM_AREA_PALETTE: tuple[str, ...] = (
    "lips-area-tech",
    "lips-area-business",
    "lips-area-science",
    "lips-area-culture",
    "lips-area-politics",
    "lips-area-sports",
)


def area_color_class(category: str) -> str:
    """Return the CSS area-color modifier class for a curated, Auto, or custom area."""
    key = category.strip().casefold()
    if key in _AREA_COLOR_MAP:
        return _AREA_COLOR_MAP[key]
    idx = sum(ord(ch) for ch in key) % len(_CUSTOM_AREA_PALETTE)
    return _CUSTOM_AREA_PALETTE[idx]


_MODE_COLOR_MAP: dict[str, str] = {
    "MATCH_STYLE": "lips-area-tech",
    "MORE_CONCISE": "lips-area-science",
    "MORE_EXPANDED": "lips-area-culture",
    "PUNCHY_HOOK_ONLY": "lips-area-business",
    "SUPPORTIVE": "lips-area-science",
    "CONTRARY": "lips-area-politics",
    "NEUTRAL": "",
    "EVOLVED_VIEW": "lips-area-culture",
}


def mode_color_class(mode_value: str) -> str:
    """Return the pastel CSS modifier class for a VoiceTuning or KnowledgeStance value."""
    return _MODE_COLOR_MAP.get(mode_value.strip().upper(), "")
