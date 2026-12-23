from __future__ import annotations

from collections.abc import Awaitable
from typing import Any

from nicegui import ui

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.config import AppConfig
from linkedin_post_studio.domain.query import HashtagQuery, MatchMode, PostSortField
from linkedin_post_studio.ui.gui import (
    hashtag_dropdown,
    layout,
    post_cards,
    post_filters,
    post_modals,
    primitives,
)
from linkedin_post_studio.ui.gui.helpers import TaskTracker, run_blocking
from linkedin_post_studio.ui.gui.import_modal import ImportPostsModal
from linkedin_post_studio.ui.gui.posts_state import (
    MAX_PAGE_SIZE,
    MIN_PAGE_SIZE,
    PostsState,
)

_INITIAL_LOAD_DELAY_SEC = 0.05


class _PostsTabController:
    """Owns the Posts archive tab state, filters, pagination, and subscriptions."""

    def __init__(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._state = PostsState(limit=ctx.config.storage.post_get_all_page_size)
        self._active_db_path = ctx.config.storage.db_path
        self._syncing_controls = False
        self._tasks = TaskTracker()

        self._post_modal = post_modals.ManagedPostModal(ctx)
        self._import_modal = ImportPostsModal(ctx)
        self._add_post_modal = post_modals.AddPostModal(ctx)

        self._build_layout()
        self._unsubscribe_config = ctx.subscribe_config_changed(self._on_config_changed)
        self._unsubscribe_posts = ctx.subscribe_posts_changed(self._on_posts_changed)
        layout.on_client_delete(self._cleanup)

        self._page_size_input.on_value_change(self._on_page_size_changed)
        self._search_input.on_value_change(lambda _: self._on_filter_or_search())
        ui.timer(_INITIAL_LOAD_DELAY_SEC, self._load_page, once=True)

    def _build_layout(self) -> None:
        with layout.page_container(), layout.panel_card(size="fill"):
            with primitives.row(wrap=True, gap="sm", shrink=True, align="center"):
                self._search_input = primitives.text_input(
                    "Search",
                    placeholder="Keywords or #tags...",
                    grow=True,
                )
                self._hashtag_menu = hashtag_dropdown.HashtagDropdownFilter(
                    fetch_hashtags=self._fetch_hashtags_page,
                    selected_hashtags=lambda: self._state.hashtags.values,
                    match_mode=lambda: self._state.hashtags.match_mode,
                    on_toggle_hashtag=self._handle_toggle_hashtag,
                    on_mode_change=self._handle_mode_change,
                    on_clear_hashtags=self._handle_clear_hashtags,
                    page_size=self._ctx.config.storage.post_get_all_page_size,
                )
                primitives.button(
                    "Add Post",
                    icon="add",
                    variant="outline",
                    on_click=self._add_post_modal.open,
                )
                primitives.button(
                    "Import",
                    icon="upload_file",
                    variant="outline",
                    on_click=self._import_modal.open,
                )

            post_filters.PostTableHeader(
                filters=self._state.filters,
                get_sort=lambda: (self._state.sort_by, self._state.sort_direction),
                on_sort=self._on_sort,
                on_filter=self._on_filter_or_search,
            )
            self._list_container = primitives.column(scroll=True)
            primitives.separator()

            with primitives.row(justify="between", shrink=True, align="center"):
                self._count_label = primitives.text("0 post(s)", tone="muted")
                with primitives.row(
                    full_width=False, shrink=True, gap="sm", align="center"
                ):
                    self._page_size_input = primitives.number_input(
                        "Rows",
                        value=self._state.pagination.limit,
                        min_val=MIN_PAGE_SIZE,
                        max_val=MAX_PAGE_SIZE,
                        step=1,
                        width="xs",
                    )
                    self._pagination = layout.pagination_bar(
                        f"Page {self._state.pagination.page}",
                        self._on_prev,
                        self._on_next,
                    )

    def _cleanup(self) -> None:
        self._unsubscribe_config()
        self._unsubscribe_posts()
        self._tasks.cancel_all()

    async def _load_page(self) -> None:
        self._state.set_limit(self._page_size_input.value)
        self._state.search_term = self._search_input.value or ""

        posts = await run_blocking(
            lambda: self._ctx.post_storage.get_all(self._state.build_query()),
            ctx=self._ctx,
        )
        if self._list_container.is_deleted:
            return
        filtered = self._state.filter_posts(posts)

        self._count_label.set_text(f"{len(filtered)} post(s)")
        self._pagination.sync(
            self._state.pagination.page,
            can_prev=self._state.pagination.can_go_prev(),
            can_next=self._state.pagination.can_go_next(len(filtered)),
        )
        post_cards.render_post_list(
            self._list_container,
            filtered,
            self._post_modal.open,
            empty_message="No posts match the current search or filters.",
        )

    async def _on_filter_or_search(self) -> None:
        self._state.pagination.reset()
        await self._load_page()

    async def _on_sort(self, field: PostSortField) -> None:
        self._state.toggle_sort(field)
        await self._load_page()

    async def _on_prev(self) -> None:
        if self._state.pagination.prev():
            await self._load_page()

    async def _on_next(self) -> None:
        self._state.pagination.next()
        await self._load_page()

    async def _fetch_hashtags_page(self, query: HashtagQuery) -> list[str]:
        return await run_blocking(
            lambda: self._ctx.post_storage.get_hashtags(query),
            ctx=self._ctx,
        )

    async def _handle_toggle_hashtag(self, tag: str, selected: bool) -> None:
        self._state.set_hashtag_selected(tag, selected)
        self._hashtag_menu.sync_summary(self._state.hashtags)
        await self._load_page()

    async def _handle_mode_change(self, mode: MatchMode) -> None:
        self._state.set_hashtag_match_mode(mode)
        self._hashtag_menu.sync_summary(self._state.hashtags)
        await self._load_page()

    async def _handle_clear_hashtags(self) -> None:
        self._state.clear_hashtags()
        self._hashtag_menu.sync_summary(self._state.hashtags)
        await self._load_page()

    def _sync_page_size_input(self, value: int) -> None:
        self._syncing_controls = True
        try:
            self._page_size_input.set_value(value)
        finally:
            self._syncing_controls = False

    def _on_page_size_changed(self, _: Any) -> Awaitable[None] | None:
        # Check _syncing_controls synchronously so programmatic set_value never
        # schedules a duplicate fetch.
        if self._syncing_controls:
            return None
        return self._on_filter_or_search()

    def _on_config_changed(self, new_cfg: AppConfig, changed: frozenset[str]) -> None:
        if "storage" not in changed:
            return
        if any(w.is_deleted for w in (self._list_container, self._page_size_input)):
            return
        db_changed = new_cfg.storage.db_path != self._active_db_path
        self._active_db_path = new_cfg.storage.db_path
        self._hashtag_menu.sync_config(
            new_cfg.storage.post_get_all_page_size,
            reset=db_changed,
        )
        if not self._state.sync_config(new_cfg, db_changed=db_changed):
            return
        if db_changed:
            self._hashtag_menu.sync_summary(self._state.hashtags)
            self._post_modal.close()
            self._import_modal.close()
        if self._page_size_input.value != self._state.pagination.limit:
            self._sync_page_size_input(self._state.pagination.limit)
        self._tasks.schedule(self._load_page())

    def _on_posts_changed(self) -> None:
        if any(w.is_deleted for w in (self._list_container, self._page_size_input)):
            return
        self._state.pagination.reset()
        self._hashtag_menu.sync_config(
            self._ctx.config.storage.post_get_all_page_size,
            reset=True,
        )
        self._tasks.schedule(self._load_page())


def build_posts_tab(ctx: AppContext) -> None:
    _PostsTabController(ctx)
