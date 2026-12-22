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
from linkedin_post_studio.ui.gui.styles import ThemeColor

_INITIAL_LOAD_DELAY_SEC = 0.05

_MODE_OPTIONS: dict[str, str] = {
    ClusterMode.HASHTAG.value: "Hashtag clusters",
    ClusterMode.SEMANTIC.value: "Semantic clusters",
}


_MIN_SIZE_OPTIONS: dict[str, str] = {
    "2": "2 posts",
    "3": "3 posts",
    "4": "4 posts",
    "5": "5 posts",
}


def _render_semantic_help_popover() -> ui.button:
    btn = primitives.icon_button(
        "info_outline",
        tooltip="About topic groups",
        shrink=True,
    )
    with btn, layout.filter_menu(size="sm", anchor="left"):
        with primitives.column(gap="sm"):
            primitives.heading("Content pillars", level=2)
            primitives.text(
                "Groups posts by meaning—even without shared hashtags—to reveal your main themes.",
                tone="muted",
            )
            primitives.heading("Similarity", level=2)
            primitives.text(
                "Higher = tighter sub-topics; lower = broader themes.",
                tone="muted",
            )
    return btn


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


def _build_semantic_tune_popover(
    state: InsightsState,
    on_change: Callable[[], Awaitable[None]],
) -> None:
    async def on_threshold_change(e: Any) -> None:
        if e.value is None or round(float(e.value), 2) == state.similarity_threshold:
            return
        state.set_semantic_params(similarity_threshold=float(e.value))
        threshold_label.set_text(f"{state.similarity_threshold:.2f}")
        await on_change()

    async def on_min_size_change(e: Any) -> None:
        if not e.value or int(e.value) == state.min_cluster_size:
            return
        state.set_semantic_params(min_cluster_size=int(e.value))
        await on_change()

    async def on_reset() -> None:
        state.reset_semantic_params()
        threshold_slider.set_value(state.similarity_threshold)
        threshold_label.set_text(f"{state.similarity_threshold:.2f}")
        min_size_select.set_value(str(state.min_cluster_size))
        await on_change()

    tune_btn = primitives.icon_button(
        "tune",
        tooltip="Clustering settings",
        shrink=True,
    )
    with tune_btn, layout.filter_menu(size="sm", anchor="left"):
        with primitives.column(gap="md"):
            with primitives.column(gap="xs"):
                with primitives.row(justify="between", align="center"):
                    primitives.heading("Similarity", level=2)
                    threshold_label = primitives.text(
                        f"{state.similarity_threshold:.2f}",
                        tone="mono",
                    )
                threshold_slider = ui.slider(
                    min=0.05,
                    max=0.60,
                    step=0.05,
                    value=state.similarity_threshold,
                    on_change=on_threshold_change,
                ).classes("w-full")
                with primitives.row(justify="between"):
                    primitives.text("Broader", tone="muted")
                    primitives.text("Narrower", tone="muted")
            with primitives.column(gap="xs"):
                primitives.heading("Min posts", level=2)
                min_size_select = primitives.select_input(
                    _MIN_SIZE_OPTIONS,
                    value=str(state.min_cluster_size),
                    width="full",
                    compact=True,
                )
                min_size_select.on_value_change(on_min_size_change)
            primitives.separator()
            with primitives.row(justify="end"):
                primitives.button("Reset", variant="flat", on_click=on_reset)


class _ClusterPostsModal:
    """Modal showing paginated posts belonging to a selected topic cluster."""

    def __init__(
        self,
        ctx: AppContext,
        state: InsightsState,
        post_modal: post_modals.ManagedPostModal,
    ) -> None:
        self._ctx = ctx
        self._state = state
        self._post_modal = post_modal

        with layout.modal_dialog(size="lg") as (self._dialog, _):
            self._dialog.on("hide", self._clear_active)
            self._header = layout.modal_header("", on_close=self.close)
            with primitives.scroll_box(height="md"):
                self._posts_box = primitives.column()
            with primitives.row(justify="between", shrink=True):
                self._pagination = layout.pagination_bar(
                    "Page 1",
                    self._on_prev,
                    self._on_next,
                )
                primitives.button("Close", variant="flat", on_click=self.close)

    @property
    def is_deleted(self) -> bool:
        return self._dialog.is_deleted

    def _clear_active(self) -> None:
        self._state.active_cluster = None

    def close(self) -> None:
        self._clear_active()
        self._dialog.close()

    async def open(self, cluster: TopicCluster) -> None:
        self._state.active_cluster = cluster
        self._state.posts_pages.reset()
        self._dialog.open()
        await self.load_posts(cluster)

    async def load_posts(self, cluster: TopicCluster) -> None:
        posts = await run_blocking(
            lambda: self._ctx.post_storage.get_all(
                self._state.build_cluster_posts_query(cluster)
            ),
            ctx=self._ctx,
        )
        if self._posts_box.is_deleted or self._state.active_cluster != cluster:
            return
        self._header.title_label.set_text(f"{cluster.label} · {cluster.count} post(s)")
        self._pagination.sync(
            self._state.posts_pages.page,
            can_prev=self._state.posts_pages.can_go_prev(),
            can_next=self._state.posts_pages.can_go_next(len(posts)),
        )
        post_cards.render_post_list(
            self._posts_box,
            posts,
            self._post_modal.open,
            empty_message="No posts found in this cluster.",
        )

    async def _on_prev(self) -> None:
        if self._state.active_cluster is not None and self._state.posts_pages.prev():
            await self.load_posts(self._state.active_cluster)

    async def _on_next(self) -> None:
        if self._state.active_cluster is not None:
            self._state.posts_pages.next()
            await self.load_posts(self._state.active_cluster)


def build_insights_tab(ctx: AppContext) -> None:
    state = InsightsState(cluster_posts_limit=ctx.config.storage.post_get_all_page_size)
    active_db_path = ctx.config.storage.db_path
    tasks = TaskTracker()

    post_modal = post_modals.ManagedPostModal(ctx)
    cluster_modal = _ClusterPostsModal(ctx, state, post_modal)

    async def refresh_after_mutation() -> None:
        await load_clusters()
        if state.active_cluster is not None:
            await cluster_modal.load_posts(state.active_cluster)

    async def _heal_stale_embeddings_if_needed() -> None:
        if state.mode != ClusterMode.SEMANTIC or ctx.offline:
            return
        stale_count = await run_blocking(
            ctx.insights_service.count_stale_embeddings,
            ctx=ctx,
        )
        if stale_count <= 0:
            return
        await layout.reembed_stale_posts_with_feedback(
            ctx,
            cluster_container,
            message=f"Updating embeddings for {stale_count} post(s)...",
        )

    load_seq = 0

    def _render_loading_state(message: str) -> None:
        cluster_container.clear()
        with (
            cluster_container,
            primitives.column(gap="sm").classes("items-center justify-center py-12"),
        ):
            ui.spinner("dots", size="md", color=ThemeColor.PRIMARY)
            primitives.text(message, tone="muted")

    async def load_clusters() -> None:
        nonlocal load_seq
        load_seq += 1
        seq = load_seq
        query = state.build_cluster_query()
        if (
            state.mode == ClusterMode.SEMANTIC
            and not ctx.insights_service.has_cached_clusters(query)
        ):
            _render_loading_state("Computing semantic clusters...")
        await _heal_stale_embeddings_if_needed()
        if cluster_container.is_deleted or seq != load_seq:
            return
        clusters = await run_blocking(
            lambda: ctx.insights_service.get_clusters(query),
            ctx=ctx,
        )
        if cluster_container.is_deleted or seq != load_seq:
            return
        cluster_count_label.set_text(f"{len(clusters)} cluster(s)")
        cluster_pagination.sync(
            state.cluster_pages.page,
            can_prev=state.cluster_pages.can_go_prev(),
            can_next=state.cluster_pages.can_go_next(len(clusters)),
        )
        _render_clusters(
            cluster_container,
            clusters,
            cluster_modal.open,
        )

    async def on_filters_changed() -> None:
        state.cluster_pages.reset()
        await load_clusters()

    def _sync_semantic_controls_visibility() -> None:
        is_semantic = state.mode == ClusterMode.SEMANTIC
        semantic_controls_row.set_visibility(is_semantic)

    async def on_mode_change(e: Any) -> None:
        if not e.value:
            return
        state.set_mode(ClusterMode(e.value))
        _sync_semantic_controls_visibility()
        await load_clusters()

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
        if state.cluster_pages.prev():
            await load_clusters()

    async def on_clusters_next() -> None:
        state.cluster_pages.next()
        await load_clusters()

    with layout.page_container(), layout.panel_card(size="fill"):
        with primitives.row(wrap=True, gap="sm", shrink=True, align="center"):
            mode_select = primitives.select_input(
                _MODE_OPTIONS,
                value=ClusterMode.HASHTAG.value,
                width="md",
                compact=True,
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
            with primitives.row(
                full_width=False, gap="xs", align="center", shrink=True
            ) as semantic_controls_row:
                _build_semantic_tune_popover(state, load_clusters)
                _render_semantic_help_popover()
            _sync_semantic_controls_visibility()

        primitives.separator()
        cluster_container = primitives.column(scroll=True)
        primitives.separator()

        with primitives.row(justify="between", shrink=True):
            cluster_count_label = primitives.text("0 cluster(s)", tone="muted")
            cluster_pagination = layout.pagination_bar(
                f"Page {state.cluster_pages.page}",
                on_clusters_prev,
                on_clusters_next,
            )

    def on_config_changed(new_cfg: AppConfig, changed: frozenset[str]) -> None:
        nonlocal active_db_path
        if "storage" not in changed and "embedding" not in changed:
            return
        if cluster_container.is_deleted or cluster_modal.is_deleted:
            return
        db_changed = new_cfg.storage.db_path != active_db_path
        active_db_path = new_cfg.storage.db_path
        embedding_changed = (
            "embedding" in changed and state.mode == ClusterMode.SEMANTIC
        )
        if not state.sync_config(new_cfg, db_changed=db_changed or embedding_changed):
            return
        if db_changed or embedding_changed:
            post_modal.close()
            cluster_modal.close()
            # On online embedding changes, config_tab runs background re-embedding and
            # notifies posts_changed upon completion to avoid concurrent re-embedding.
            if db_changed or ctx.offline:
                tasks.schedule(load_clusters())
        elif state.active_cluster is not None:
            tasks.schedule(cluster_modal.load_posts(state.active_cluster))

    def on_posts_changed() -> None:
        if cluster_container.is_deleted or cluster_modal.is_deleted:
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
