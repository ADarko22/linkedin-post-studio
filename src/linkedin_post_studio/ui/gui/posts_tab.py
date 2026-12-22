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


def build_posts_tab(ctx: AppContext) -> None:
    state = PostsState(limit=ctx.config.storage.post_get_all_page_size)
    active_db_path = ctx.config.storage.db_path
    syncing_controls = False
    tasks = TaskTracker()

    async def load_page() -> None:
        state.set_limit(page_size_input.value)
        state.search_term = search_input.value or ""

        posts = await run_blocking(
            lambda: ctx.post_storage.get_all(state.build_query()),
            ctx=ctx,
        )
        if list_container.is_deleted:
            return
        filtered = state.filter_posts(posts)

        count_label.set_text(f"{len(filtered)} post(s)")
        pagination.sync(
            state.pagination.page,
            can_prev=state.pagination.can_go_prev(),
            can_next=state.pagination.can_go_next(len(filtered)),
        )
        post_cards.render_post_list(
            list_container,
            filtered,
            post_modal.open,
            empty_message="No posts match the current search or filters.",
        )

    post_modal = post_modals.ManagedPostModal(ctx)
    import_modal = ImportPostsModal(ctx)
    add_post_modal = post_modals.AddPostModal(ctx)

    async def on_filter_or_search() -> None:
        state.pagination.reset()
        await load_page()

    async def on_sort(field: PostSortField) -> None:
        state.toggle_sort(field)
        await load_page()

    async def on_prev() -> None:
        if state.pagination.prev():
            await load_page()

    async def on_next() -> None:
        state.pagination.next()
        await load_page()

    async def fetch_hashtags_page(query: HashtagQuery) -> list[str]:
        return await run_blocking(
            lambda: ctx.post_storage.get_hashtags(query),
            ctx=ctx,
        )

    async def handle_toggle_hashtag(tag: str, selected: bool) -> None:
        state.set_hashtag_selected(tag, selected)
        hashtag_menu.sync_summary(state.hashtags)
        await load_page()

    async def handle_mode_change(mode: MatchMode) -> None:
        state.set_hashtag_match_mode(mode)
        hashtag_menu.sync_summary(state.hashtags)
        await load_page()

    async def handle_clear_hashtags() -> None:
        state.clear_hashtags()
        hashtag_menu.sync_summary(state.hashtags)
        await load_page()

    with layout.page_container(), layout.panel_card(size="fill"):
        with primitives.row(wrap=True, gap="sm", shrink=True, align="center"):
            search_input = primitives.text_input(
                "Search",
                placeholder="Keywords or #tags...",
                grow=True,
            )

            hashtag_menu = hashtag_dropdown.HashtagDropdownFilter(
                fetch_hashtags=fetch_hashtags_page,
                selected_hashtags=lambda: state.hashtags.values,
                match_mode=lambda: state.hashtags.match_mode,
                on_toggle_hashtag=handle_toggle_hashtag,
                on_mode_change=handle_mode_change,
                on_clear_hashtags=handle_clear_hashtags,
                page_size=ctx.config.storage.post_get_all_page_size,
            )

            primitives.button(
                "Add Post",
                icon="add",
                variant="outline",
                tooltip="Paste a post manually",
                on_click=add_post_modal.open,
            )
            primitives.button(
                "Import",
                icon="upload_file",
                variant="outline",
                tooltip="Import posts from LinkedIn Shares.csv",
                on_click=import_modal.open,
            )

        post_filters.PostTableHeader(
            filters=state.filters,
            get_sort=lambda: (state.sort_by, state.sort_direction),
            on_sort=on_sort,
            on_filter=on_filter_or_search,
        )
        list_container = primitives.column(scroll=True)
        primitives.separator()

        with primitives.row(justify="between", shrink=True, align="center"):
            count_label = primitives.text("0 post(s)", tone="muted")
            with primitives.row(
                full_width=False, shrink=True, gap="sm", align="center"
            ):
                page_size_input = primitives.number_input(
                    "Rows",
                    value=state.pagination.limit,
                    min_val=MIN_PAGE_SIZE,
                    max_val=MAX_PAGE_SIZE,
                    step=1,
                    width="xs",
                )
                pagination = layout.pagination_bar(
                    f"Page {state.pagination.page}", on_prev, on_next
                )

    def _sync_page_size_input(value: int) -> None:
        nonlocal syncing_controls
        syncing_controls = True
        try:
            page_size_input.set_value(value)
        finally:
            syncing_controls = False

    def on_page_size_changed(_: Any) -> Awaitable[None] | None:
        # Check syncing_controls synchronously so programmatic set_value never
        # schedules a duplicate fetch.
        if syncing_controls:
            return None
        return on_filter_or_search()

    def on_config_changed(new_cfg: AppConfig, changed: frozenset[str]) -> None:
        nonlocal active_db_path
        if "storage" not in changed:
            return
        if any(w.is_deleted for w in (list_container, page_size_input)):
            return
        db_changed = new_cfg.storage.db_path != active_db_path
        active_db_path = new_cfg.storage.db_path
        hashtag_menu.sync_config(
            new_cfg.storage.post_get_all_page_size,
            reset=db_changed,
        )
        if not state.sync_config(new_cfg, db_changed=db_changed):
            return
        if db_changed:
            hashtag_menu.sync_summary(state.hashtags)
            post_modal.close()
            import_modal.close()
        if page_size_input.value != state.pagination.limit:
            _sync_page_size_input(state.pagination.limit)
        tasks.schedule(load_page())

    def on_posts_changed() -> None:
        if any(w.is_deleted for w in (list_container, page_size_input)):
            return
        state.pagination.reset()
        hashtag_menu.sync_config(
            ctx.config.storage.post_get_all_page_size,
            reset=True,
        )
        tasks.schedule(load_page())

    unsubscribe_config = ctx.subscribe_config_changed(on_config_changed)
    unsubscribe_posts = ctx.subscribe_posts_changed(on_posts_changed)

    def _cleanup() -> None:
        unsubscribe_config()
        unsubscribe_posts()
        tasks.cancel_all()

    layout.on_client_delete(_cleanup)

    page_size_input.on_value_change(on_page_size_changed)
    search_input.on_value_change(lambda _: on_filter_or_search())
    ui.timer(_INITIAL_LOAD_DELAY_SEC, load_page, once=True)
