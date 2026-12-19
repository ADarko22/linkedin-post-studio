from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui

from linkedin_post_studio.domain.query import HashtagQuery, MatchMode, MultiValueFilter
from linkedin_post_studio.ui.gui import layout, primitives
from linkedin_post_studio.ui.gui.hashtag_picker_state import (
    HashtagFetchRequest,
    HashtagPickerState,
)
from linkedin_post_studio.ui.gui.styles import ThemeColor


class HashtagDropdownFilter:
    """Dropdown menu with DB search, scrollable checkbox items, and paged loading."""

    def __init__(
        self,
        *,
        fetch_hashtags: Callable[[HashtagQuery], Awaitable[list[str]]],
        selected_hashtags: Callable[[], list[str]],
        match_mode: Callable[[], MatchMode],
        on_toggle_hashtag: Callable[[str, bool], Awaitable[None] | None],
        on_mode_change: Callable[[MatchMode], Awaitable[None] | None],
        on_clear_hashtags: Callable[[], Awaitable[None] | None] | None = None,
        page_size: int = 20,
    ) -> None:
        self._fetch_hashtags = fetch_hashtags
        self._selected_hashtags = selected_hashtags
        self._match_mode = match_mode
        self._on_toggle_hashtag = on_toggle_hashtag
        self._on_mode_change = on_mode_change
        self._on_clear_hashtags = on_clear_hashtags

        self._state = HashtagPickerState(page_size=page_size)
        self._checkboxes: dict[str, ui.checkbox] = {}
        self._syncing: bool = False
        self._fetch_failed: bool = False
        self._search_timer: ui.timer | None = None

        initial_selected = self._selected_hashtags()

        with primitives.row(full_width=False, shrink=True, gap="xs", align="center"):
            self._trigger_btn = primitives.button(
                HashtagPickerState.format_trigger_label(len(initial_selected)),
                icon="tag",
                variant="outline",
            )
            self._mode_toggle = primitives.toggle_group(
                {MatchMode.OR.value: "OR", MatchMode.AND.value: "AND"},
                value=self._match_mode().value,
            )

        with (
            self._trigger_btn,
            layout.filter_menu(
                size="dropdown",
                anchor="right",
                fit=False,
                no_focus=True,
            ) as self._menu,
        ):
            with primitives.row(align="center", gap="xs", no_wrap=True):
                self._filter_input = primitives.text_input(
                    "Filter hashtags",
                    placeholder="Type to search...",
                    clearable=True,
                    grow=True,
                )
                self._clear_btn = primitives.icon_button(
                    "deselect",
                    tooltip="Deselect all hashtags",
                    shrink=True,
                    on_click=self._on_clear_click,
                )
            self._items_scroll = primitives.hashtag_scroll_column()
            self._empty_label = primitives.text("No matching hashtags", tone="empty")
            self._load_more_btn = primitives.button(
                "Load more",
                variant="flat",
                size="sm",
                on_click=self._on_load_more_click,
            )

        self._sync_clear_button(len(initial_selected))
        self._sync_fetch_controls()

        self._menu.on("show", self._on_menu_open)
        self._filter_input.on_value_change(self._on_search_changed)
        self._mode_toggle.on_value_change(self._on_mode_changed)

    def sync_summary(self, filter_state: MultiValueFilter[str]) -> None:
        count = len(filter_state.values)
        self._trigger_btn.set_text(HashtagPickerState.format_trigger_label(count))
        self._sync_clear_button(count)

        selected_set = set(filter_state.values)
        self._syncing = True
        try:
            if self._mode_toggle.value != filter_state.match_mode.value:
                self._mode_toggle.value = filter_state.match_mode.value
            for tag, cb in self._checkboxes.items():
                should_be_checked = tag in selected_set
                if cb.value != should_be_checked:
                    cb.value = should_be_checked
        finally:
            self._syncing = False

    def sync_config(self, page_size: int, *, reset: bool = False) -> None:
        if not self._state.sync_page_size(page_size, reset=reset):
            return
        self._cancel_search_timer()
        if reset and self._filter_input.value:
            self._syncing = True
            try:
                self._filter_input.set_value("")
            finally:
                self._syncing = False
        self._fetch_failed = False
        self._checkboxes.clear()
        self._items_scroll.clear()
        self._menu.close()
        self._sync_fetch_controls()

    def _sync_clear_button(self, selected_count: int) -> None:
        supports_clear = self._on_clear_hashtags is not None
        self._clear_btn.set_visibility(supports_clear)
        can_clear = supports_clear and selected_count > 0
        self._clear_btn.set_enabled(can_clear)
        primitives.set_button_color(
            self._clear_btn, ThemeColor.PRIMARY if can_clear else ThemeColor.SUBTLE
        )

    def _sync_fetch_controls(self) -> None:
        has_items = len(self._state.loaded_items) > 0
        show_empty = (
            not has_items
            and not self._state.loading
            and (self._state.fetched_once or self._fetch_failed)
        )
        # Keep the fixed-height scroll area visible while loading to prevent typing jitter.
        self._items_scroll.set_visibility(not show_empty)
        self._empty_label.set_text(
            "Failed to load hashtags" if self._fetch_failed else "No matching hashtags"
        )
        self._empty_label.set_visibility(show_empty)
        self._load_more_btn.set_visibility(self._state.has_more)
        self._load_more_btn.set_text(
            "Loading..." if self._state.loading else "Load more"
        )
        self._load_more_btn.set_enabled(not self._state.loading)

    def _cancel_search_timer(self) -> None:
        if self._search_timer is not None:
            self._search_timer.cancel()
            self._search_timer = None

    async def _on_menu_open(self, _: Any) -> None:
        req = self._state.start_initial_fetch()
        if req is None:
            return
        await self._execute_fetch(req)

    def _on_search_changed(self, event: Any) -> Awaitable[None] | None:
        # Check _syncing synchronously so programmatic clearing in sync_config
        # never schedules a search or debounce timer.
        if self._syncing:
            return None
        self._cancel_search_timer()
        raw = (event.value or "").strip()
        if not raw:
            return self._apply_search(None)

        async def _debounced_search() -> None:
            self._search_timer = None
            await self._apply_search(raw)

        self._search_timer = ui.timer(0.25, _debounced_search, once=True)
        return None

    async def _apply_search(self, raw: str | None) -> None:
        req = self._state.start_search(raw)
        if req is None:
            return
        await self._execute_fetch(req)

    async def _on_load_more_click(self, _: Any) -> None:
        req = self._state.start_next_page()
        if req is None:
            return
        await self._execute_fetch(req)

    async def _execute_fetch(self, req: HashtagFetchRequest) -> None:
        self._fetch_failed = False
        self._sync_fetch_controls()
        try:
            batch = await self._fetch_hashtags(req.query)
        except Exception:
            self._state.fail_fetch(req.seq)
            if req.seq == self._state.fetch_seq:
                self._fetch_failed = True
                if not self._items_scroll.is_deleted:
                    self._sync_fetch_controls()
            raise

        if self._items_scroll.is_deleted:
            return

        result = self._state.apply_fetch_result(
            req.seq,
            page=req.page,
            append=req.append,
            batch=batch,
        )
        if not result.applied:
            return

        if not req.append:
            self._checkboxes.clear()
            self._items_scroll.clear()

        selected_set = set(self._selected_hashtags())
        with self._items_scroll:
            for tag in result.added_items:
                cb = primitives.checkbox(tag, value=tag in selected_set)
                cb.on_value_change(lambda e, t=tag: self._on_checkbox_changed(t, e))
                self._checkboxes[tag] = cb

        self._sync_fetch_controls()

    def _on_checkbox_changed(self, tag: str, event: Any) -> Awaitable[None] | None:
        # Check _syncing synchronously before returning an awaitable so programmatic
        # value updates in sync_summary never schedule redundant callbacks.
        if self._syncing:
            return None
        return self._invoke_callback(self._on_toggle_hashtag, tag, bool(event.value))

    def _on_mode_changed(self, event: Any) -> Awaitable[None] | None:
        if self._syncing or not event.value:
            return None
        return self._invoke_callback(self._on_mode_change, MatchMode(event.value))

    async def _on_clear_click(self, _: Any) -> None:
        await self._invoke_callback(self._on_clear_hashtags)

    @staticmethod
    async def _invoke_callback(
        cb: Callable[..., Awaitable[None] | None] | None,
        *args: Any,
    ) -> None:
        if cb is None:
            return
        result = cb(*args)
        if inspect.isawaitable(result):
            await result
