from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui

from linkedin_post_studio.domain.post import PostOrigin, PostStatus
from linkedin_post_studio.domain.query import PostSortField, SortDirection
from linkedin_post_studio.ui.gui import layout, primitives
from linkedin_post_studio.ui.gui.formatting import ORIGIN_LABELS, STATUS_LABELS
from linkedin_post_studio.ui.gui.helpers import PostFilterValues
from linkedin_post_studio.ui.gui.styles import ThemeColor


class _OriginStatusFilterSection:
    """Shared Origin & Status checkbox controls with synchronous re-entrancy guard."""

    def __init__(
        self,
        values: PostFilterValues,
        on_change: Callable[[], Awaitable[None]],
    ) -> None:
        self._values = values
        self._on_change = on_change
        self._syncing = False
        self._origin_boxes: dict[PostOrigin, ui.checkbox] = {}
        self._status_boxes: dict[PostStatus, ui.checkbox] = {}

        primitives.filter_section_label("Origin")
        with primitives.filter_checkbox_group():
            for origin in PostOrigin:
                box = primitives.checkbox(
                    ORIGIN_LABELS.get(origin, origin.value),
                    value=origin in values.origins,
                )
                box.on_value_change(
                    lambda e, o=origin: self._on_origin_changed(o, bool(e.value))
                )
                self._origin_boxes[origin] = box

        primitives.filter_section_label("Status")
        with primitives.filter_checkbox_group():
            for status in PostStatus:
                box = primitives.checkbox(
                    STATUS_LABELS.get(status, status.value),
                    value=status in values.statuses,
                )
                box.on_value_change(
                    lambda e, s=status: self._on_status_changed(s, bool(e.value))
                )
                self._status_boxes[status] = box

    def reset_fields(self) -> None:
        # Guard synchronously because NiceGUI dispatches set_value listeners inline.
        self._syncing = True
        try:
            self._values.origins = []
            self._values.statuses = []
            for box in self._origin_boxes.values():
                box.set_value(False)
            for box in self._status_boxes.values():
                box.set_value(False)
        finally:
            self._syncing = False

    async def clear(self) -> None:
        self.reset_fields()
        await self._on_change()

    def _on_origin_changed(
        self, origin: PostOrigin, checked: bool
    ) -> Awaitable[None] | None:
        if self._syncing:
            return None
        if checked and origin not in self._values.origins:
            self._values.origins.append(origin)
        elif not checked and origin in self._values.origins:
            self._values.origins.remove(origin)
        return self._on_change()

    def _on_status_changed(
        self, status: PostStatus, checked: bool
    ) -> Awaitable[None] | None:
        if self._syncing:
            return None
        if checked and status not in self._values.statuses:
            self._values.statuses.append(status)
        elif not checked and status in self._values.statuses:
            self._values.statuses.remove(status)
        return self._on_change()


class _DateRangeFilterSection:
    """Shared Created Date From/To controls with synchronous re-entrancy guard."""

    def __init__(
        self,
        values: PostFilterValues,
        on_change: Callable[[], Awaitable[None]],
    ) -> None:
        self._values = values
        self._on_change = on_change
        self._syncing = False

        primitives.filter_section_label("Created Date")
        with primitives.filter_date_grid():
            self._from_input = primitives.date_input(
                label="From",
                value=values.date_from,
                clearable=True,
            )
            self._to_input = primitives.date_input(
                label="To",
                value=values.date_to,
                clearable=True,
            )

        self._from_input.on_value_change(self._on_from_changed)
        self._to_input.on_value_change(self._on_to_changed)

    def reset_fields(self) -> None:
        self._syncing = True
        try:
            self._values.date_from = ""
            self._values.date_to = ""
            self._from_input.set_value("")
            self._to_input.set_value("")
        finally:
            self._syncing = False

    async def clear(self) -> None:
        self.reset_fields()
        await self._on_change()

    def _on_from_changed(self, event: Any) -> Awaitable[None] | None:
        if self._syncing:
            return None
        self._values.date_from = str(event.value or "")
        return self._on_change()

    def _on_to_changed(self, event: Any) -> Awaitable[None] | None:
        if self._syncing:
            return None
        self._values.date_to = str(event.value or "")
        return self._on_change()


def _filter_menu_footer(
    on_clear: Callable[..., Any],
    on_done: Callable[..., Any],
) -> None:
    with primitives.row(justify="between"):
        primitives.button("Clear", variant="flat", size="sm", on_click=on_clear)
        primitives.button("Done", variant="flat", size="sm", on_click=on_done)


class PostFilterMenuButton:
    """Toolbar filter menu button combining Origin, Status, and Created Date filters."""

    def __init__(
        self,
        *,
        values: PostFilterValues,
        on_change: Callable[[], Awaitable[None]],
        extra_builder: Callable[[], None] | None = None,
    ) -> None:
        self._values = values
        self._on_change = on_change

        self.button = primitives.icon_button(
            "filter_list",
            color=ThemeColor.PRIMARY if values.has_active else ThemeColor.MUTED,
            tooltip="Filters",
        )

        async def _notify_change() -> None:
            self._refresh_indicator()
            await self._on_change()

        with self.button, layout.filter_menu() as menu:
            self.menu = menu
            primitives.heading("Filters", level=2)
            os_section = _OriginStatusFilterSection(values, _notify_change)
            date_section = _DateRangeFilterSection(values, _notify_change)
            if extra_builder is not None:
                extra_builder()

            async def _clear_all() -> None:
                os_section.reset_fields()
                date_section.reset_fields()
                await _notify_change()

            _filter_menu_footer(_clear_all, menu.close)

    def _refresh_indicator(self) -> None:
        primitives.set_button_color(
            self.button,
            ThemeColor.PRIMARY if self._values.has_active else ThemeColor.MUTED,
        )


class PostTableHeader:
    """Aligned post table header with per-column sorting and filter popovers."""

    def __init__(
        self,
        *,
        filters: PostFilterValues,
        get_sort: Callable[[], tuple[PostSortField, SortDirection]],
        on_sort: Callable[[PostSortField], Awaitable[None]],
        on_filter: Callable[[], Awaitable[None]],
        selectable: bool = False,
        on_select_all: Callable[[bool], Any] | None = None,
    ) -> None:
        self._filters = filters
        self._get_sort = get_sort
        self._on_sort = on_sort
        self._on_filter = on_filter
        self.select_all_box: ui.checkbox | None = None

        with (
            primitives.table_header_row(),
            primitives.row(justify="between", no_wrap=True, gap="md"),
        ):
            if selectable:
                with primitives.post_cell("select"):
                    self.select_all_box = primitives.checkbox(value=True, compact=True)
                    if on_select_all is not None:
                        self.select_all_box.on_value_change(
                            lambda e: on_select_all(bool(e.value))
                        )
            primitives.table_header_label("Post", grow=True)

            with primitives.row(full_width=False, shrink=True, gap="sm", no_wrap=True):
                with primitives.post_cell("words"):
                    _, self._words_icon = primitives.table_sort_trigger(
                        "Words",
                        tooltip="Sort by word count",
                        on_click=lambda: self._handle_sort(PostSortField.WORD_COUNT),
                    )

                with primitives.post_cell("date"):
                    _, self._date_icon = primitives.table_sort_trigger(
                        "Date",
                        tooltip="Sort by created date",
                        on_click=lambda: self._handle_sort(PostSortField.CREATED_AT),
                    )
                    self._date_filter_btn = primitives.icon_button(
                        "filter_alt",
                        size="xs",
                        color=(
                            ThemeColor.PRIMARY
                            if filters.has_date_filter
                            else ThemeColor.MUTED
                        ),
                        tooltip="Filter by date range",
                    )
                    with self._date_filter_btn, layout.filter_menu(size="sm") as d_menu:
                        date_section = _DateRangeFilterSection(
                            filters, self._notify_filter
                        )
                        _filter_menu_footer(date_section.clear, d_menu.close)

                with primitives.post_cell("status"):
                    primitives.table_header_label("Origin · Status")
                    self._os_filter_btn = primitives.icon_button(
                        "filter_alt",
                        size="xs",
                        color=(
                            ThemeColor.PRIMARY
                            if filters.has_origin_status_filter
                            else ThemeColor.MUTED
                        ),
                        tooltip="Filter by origin & status",
                    )
                    with self._os_filter_btn, layout.filter_menu(size="sm") as os_menu:
                        os_section = _OriginStatusFilterSection(
                            filters, self._notify_filter
                        )
                        _filter_menu_footer(os_section.clear, os_menu.close)

        self.refresh()

    async def _handle_sort(self, field: PostSortField) -> None:
        await self._on_sort(field)
        self.refresh()

    async def _notify_filter(self) -> None:
        self.refresh()
        await self._on_filter()

    def refresh(self) -> None:
        sort_by, sort_dir = self._get_sort()
        arrow = "arrow_upward" if sort_dir == SortDirection.ASC else "arrow_downward"
        primitives.set_icon_name(
            self._words_icon,
            arrow if sort_by == PostSortField.WORD_COUNT else "unfold_more",
        )
        primitives.set_icon_name(
            self._date_icon,
            arrow if sort_by == PostSortField.CREATED_AT else "unfold_more",
        )
        primitives.set_button_color(
            self._date_filter_btn,
            ThemeColor.PRIMARY if self._filters.has_date_filter else ThemeColor.MUTED,
        )
        primitives.set_button_color(
            self._os_filter_btn,
            ThemeColor.PRIMARY
            if self._filters.has_origin_status_filter
            else ThemeColor.MUTED,
        )
