from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from nicegui import ui

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.config import AppConfig
from linkedin_post_studio.domain.insights import ClusterMode, TopicCluster
from linkedin_post_studio.domain.query import SortDirection
from linkedin_post_studio.ui.gui import (
    formatting,
    layout,
    post_cards,
    post_filters,
    post_modals,
    primitives,
)
from linkedin_post_studio.ui.gui.helpers import TaskTracker, run_blocking
from linkedin_post_studio.ui.gui.insights_state import InsightsState

_INITIAL_LOAD_DELAY_SEC = 0.05

_MODE_OPTIONS: dict[str, str] = {
    ClusterMode.HASHTAG.value: "Hashtags",
    ClusterMode.SEMANTIC.value: "Semantic (soon)",
}


def _render_clusters(
    container: ui.column,
    clusters: list[TopicCluster],
    on_select: Callable[[TopicCluster], Any],
) -> None:
    container.clear()
    with container:
        if not clusters:
            primitives.text(
                "No topic clusters match the current filters.", tone="empty"
            )
            return
        counts = [cluster.count for cluster in clusters]
        min_count = min(counts)
        max_count = max(counts)
        with primitives.cluster_grid():
            for cluster in clusters:
                post_cards.topic_cluster_card(
                    cluster,
                    size_tier=formatting.cluster_size_tier(
                        cluster.count, min_count, max_count
                    ),
                    on_click=on_select,
                )


def build_insights_tab(ctx: AppContext) -> None:
    state = InsightsState(cluster_posts_limit=ctx.config.storage.post_get_all_page_size)
    active_db_path = ctx.config.storage.db_path
    syncing_controls = False
    tasks = TaskTracker()

    async def refresh_after_mutation() -> None:
        await load_clusters()
        if state.active_cluster is not None:
            await load_cluster_modal_posts(state.active_cluster)

    post_modal = post_modals.ManagedPostModal(ctx)

    def clear_active_cluster() -> None:
        state.active_cluster = None

    def close_cluster_modal() -> None:
        clear_active_cluster()
        cluster_dialog.close()

    with layout.modal_dialog(size="lg") as (cluster_dialog, _):
        cluster_dialog.on("hide", clear_active_cluster)
        cluster_modal_header = layout.modal_header("", on_close=close_cluster_modal)
        with primitives.scroll_box(height="md"):
            cluster_posts_box = primitives.column()
        with primitives.row(justify="between", shrink=True):
            cluster_posts_pagination = layout.pagination_bar(
                "Page 1",
                lambda: on_cluster_posts_prev(),
                lambda: on_cluster_posts_next(),
            )
            primitives.button("Close", variant="flat", on_click=close_cluster_modal)

    async def load_cluster_modal_posts(cluster: TopicCluster) -> None:
        posts = await run_blocking(
            lambda: ctx.post_storage.get_all(
                state.build_cluster_posts_query(cluster.key)
            ),
            ctx=ctx,
        )
        if cluster_posts_box.is_deleted or state.active_cluster != cluster:
            return
        cluster_modal_header.title_label.set_text(
            f"{cluster.label} · {cluster.count} post(s)"
        )
        cluster_posts_pagination.sync(
            state.cluster_posts_page,
            can_prev=state.can_go_prev_cluster_posts(),
            can_next=state.can_go_next_cluster_posts(len(posts)),
        )
        post_cards.render_post_list(
            cluster_posts_box,
            posts,
            post_modal.open,
            empty_message="No posts found in this cluster.",
        )

    async def open_cluster_modal(cluster: TopicCluster) -> None:
        state.active_cluster = cluster
        state.reset_cluster_posts_page()
        cluster_dialog.open()
        await load_cluster_modal_posts(cluster)

    async def on_cluster_posts_prev() -> None:
        if state.active_cluster is not None and state.prev_cluster_posts_page():
            await load_cluster_modal_posts(state.active_cluster)

    async def on_cluster_posts_next() -> None:
        if state.active_cluster is not None:
            state.next_cluster_posts_page()
            await load_cluster_modal_posts(state.active_cluster)

    async def load_clusters() -> None:
        clusters = await run_blocking(
            lambda: ctx.post_storage.get_clusters(state.build_cluster_query()),
            ctx=ctx,
        )
        if cluster_container.is_deleted:
            return
        cluster_count_label.set_text(f"{len(clusters)} cluster(s)")
        cluster_pagination.sync(
            state.cluster_page,
            can_prev=state.can_go_prev_clusters(),
            can_next=state.can_go_next_clusters(len(clusters)),
        )
        _render_clusters(
            cluster_container,
            clusters,
            open_cluster_modal,
        )

    async def on_filters_changed() -> None:
        state.reset_cluster_page()
        await load_clusters()

    def _sync_mode_select(mode_value: str) -> None:
        nonlocal syncing_controls
        syncing_controls = True
        try:
            mode_select.set_value(mode_value)
        finally:
            syncing_controls = False

    def on_mode_change(e: Any) -> Awaitable[None] | None:
        if syncing_controls or not e.value:
            return None
        selected_mode = ClusterMode(e.value)

        # todo handle other clusters and remove this if
        if selected_mode != ClusterMode.HASHTAG:
            primitives.notify("This clustering mode is coming soon.", type="info")
            _sync_mode_select(state.mode.value)
            return None

        state.set_mode(selected_mode)
        return load_clusters()

    async def on_toggle_cluster_sort() -> None:
        direction = state.toggle_cluster_sort_direction()
        primitives.set_button_icon(
            cluster_sort_btn,
            "arrow_upward" if direction == SortDirection.ASC else "arrow_downward",
        )
        cluster_sort_btn.tooltip(
            "Cluster order: ascending count"
            if direction == SortDirection.ASC
            else "Cluster order: descending count"
        )
        await load_clusters()

    async def on_clusters_prev() -> None:
        if state.prev_cluster_page():
            await load_clusters()

    async def on_clusters_next() -> None:
        state.next_cluster_page()
        await load_clusters()

    with layout.page_container(), layout.panel_card(size="fill"):
        with primitives.row(wrap=True, gap="sm", shrink=True, align="center"):
            mode_select = primitives.select_input(
                _MODE_OPTIONS,
                value=ClusterMode.HASHTAG.value,
                width="sm",
                compact=True,
                tooltip="Clustering mode",
            )
            post_filters.PostFilterMenuButton(
                values=state.filters,
                on_change=on_filters_changed,
            )
            cluster_sort_btn = primitives.icon_button(
                "arrow_downward",
                tooltip="Cluster order: descending count",
                on_click=on_toggle_cluster_sort,
                shrink=True,
            )
            primitives.icon_button(
                "refresh",
                tooltip="Refresh clusters",
                on_click=load_clusters,
                shrink=True,
            )

        primitives.separator()
        cluster_container = primitives.column(scroll=True)
        primitives.separator()

        with primitives.row(justify="between", shrink=True):
            cluster_count_label = primitives.text("0 cluster(s)", tone="muted")
            cluster_pagination = layout.pagination_bar(
                f"Page {state.cluster_page}",
                on_clusters_prev,
                on_clusters_next,
            )

    def on_config_changed(new_cfg: AppConfig, changed: frozenset[str]) -> None:
        nonlocal active_db_path
        if "storage" not in changed:
            return
        if any(w.is_deleted for w in (cluster_container, cluster_dialog)):
            return
        db_changed = new_cfg.storage.db_path != active_db_path
        active_db_path = new_cfg.storage.db_path
        if not state.sync_config(new_cfg, db_changed=db_changed):
            return
        if db_changed:
            post_modal.close()
            cluster_dialog.close()
            tasks.schedule(load_clusters())
        elif state.active_cluster is not None:
            tasks.schedule(load_cluster_modal_posts(state.active_cluster))

    def on_posts_changed() -> None:
        if any(w.is_deleted for w in (cluster_container, cluster_dialog)):
            return
        tasks.schedule(refresh_after_mutation())

    unsubscribe_config = ctx.subscribe_config_changed(on_config_changed)
    unsubscribe_posts = ctx.subscribe_posts_changed(on_posts_changed)

    def _cleanup() -> None:
        unsubscribe_config()
        unsubscribe_posts()
        tasks.cancel_all()

    layout.on_client_delete(_cleanup)

    mode_select.on_value_change(on_mode_change)
    ui.timer(_INITIAL_LOAD_DELAY_SEC, load_clusters, once=True)
