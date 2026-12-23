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
        shrink=True,
    )
    with btn, layout.filter_menu(size="sm", anchor="left"), primitives.column(gap="sm"):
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
        shrink=True,
    )
    with (
        tune_btn,
        layout.filter_menu(size="sm", anchor="left"),
        primitives.column(gap="md"),
    ):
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


class _InsightsTabController:
    """Owns the Insights tab state, cluster loading, and config/post subscriptions."""

    def __init__(self, ctx: AppContext) -> None:
        self._ctx = ctx
        self._state = InsightsState(
            cluster_posts_limit=ctx.config.storage.post_get_all_page_size
        )
        self._active_db_path = ctx.config.storage.db_path
        self._tasks = TaskTracker()
        self._load_seq = 0

        self._post_modal = post_modals.ManagedPostModal(ctx)
        self._cluster_modal = _ClusterPostsModal(ctx, self._state, self._post_modal)

        self._build_layout()
        self._unsubscribe_config = ctx.subscribe_config_changed(self._on_config_changed)
        self._unsubscribe_posts = ctx.subscribe_posts_changed(self._on_posts_changed)
        layout.on_client_delete(self._cleanup)

        self._mode_select.on_value_change(self._on_mode_change)
        ui.timer(_INITIAL_LOAD_DELAY_SEC, self._load_clusters, once=True)

    def _build_layout(self) -> None:
        with layout.page_container(), layout.panel_card(size="fill"):
            with primitives.row(wrap=True, gap="sm", shrink=True, align="center"):
                self._mode_select = primitives.select_input(
                    _MODE_OPTIONS,
                    value=ClusterMode.HASHTAG.value,
                    width="md",
                    compact=True,
                )
                post_filters.PostFilterMenuButton(
                    values=self._state.filters,
                    on_change=self._on_filters_changed,
                )
                self._cluster_sort_btn = primitives.icon_button(
                    "arrow_downward",
                    on_click=self._on_toggle_cluster_sort,
                    shrink=True,
                )
                primitives.icon_button(
                    "refresh",
                    on_click=self._load_clusters,
                    shrink=True,
                )
                with primitives.row(
                    full_width=False, gap="xs", align="center", shrink=True
                ) as self._semantic_controls_row:
                    _build_semantic_tune_popover(self._state, self._load_clusters)
                    _render_semantic_help_popover()
                self._sync_semantic_controls_visibility()

            primitives.separator()
            self._cluster_container = primitives.column(scroll=True)
            primitives.separator()

            with primitives.row(justify="between", shrink=True):
                self._cluster_count_label = primitives.text(
                    "0 cluster(s)", tone="muted"
                )
                self._cluster_pagination = layout.pagination_bar(
                    f"Page {self._state.cluster_pages.page}",
                    self._on_clusters_prev,
                    self._on_clusters_next,
                )

    def _cleanup(self) -> None:
        self._unsubscribe_config()
        self._unsubscribe_posts()
        self._tasks.cancel_all()

    async def _refresh_after_mutation(self) -> None:
        await self._load_clusters()
        if self._state.active_cluster is not None:
            await self._cluster_modal.load_posts(self._state.active_cluster)

    async def _heal_stale_embeddings_if_needed(self) -> None:
        if self._state.mode != ClusterMode.SEMANTIC or self._ctx.offline:
            return
        stale_count = await run_blocking(
            self._ctx.insights_service.count_stale_embeddings,
            ctx=self._ctx,
        )
        if stale_count <= 0:
            return
        await layout.reembed_stale_posts_with_feedback(
            self._ctx,
            self._cluster_container,
            message=f"Updating embeddings for {stale_count} post(s)...",
        )

    def _render_loading_state(self, message: str) -> None:
        self._cluster_container.clear()
        with (
            self._cluster_container,
            primitives.column(gap="sm").classes("items-center justify-center py-12"),
        ):
            ui.spinner("dots", size="md", color=ThemeColor.PRIMARY)
            primitives.text(message, tone="muted")

    async def _load_clusters(self) -> None:
        self._load_seq += 1
        seq = self._load_seq
        query = self._state.build_cluster_query()
        if (
            self._state.mode == ClusterMode.SEMANTIC
            and not self._ctx.insights_service.has_cached_clusters(query)
        ):
            self._render_loading_state("Computing semantic clusters...")
        await self._heal_stale_embeddings_if_needed()
        if self._cluster_container.is_deleted or seq != self._load_seq:
            return
        clusters = await run_blocking(
            lambda: self._ctx.insights_service.get_clusters(query),
            ctx=self._ctx,
        )
        if self._cluster_container.is_deleted or seq != self._load_seq:
            return
        self._cluster_count_label.set_text(f"{len(clusters)} cluster(s)")
        self._cluster_pagination.sync(
            self._state.cluster_pages.page,
            can_prev=self._state.cluster_pages.can_go_prev(),
            can_next=self._state.cluster_pages.can_go_next(len(clusters)),
        )
        _render_clusters(
            self._cluster_container,
            clusters,
            self._cluster_modal.open,
        )

    async def _on_filters_changed(self) -> None:
        self._state.cluster_pages.reset()
        await self._load_clusters()

    def _sync_semantic_controls_visibility(self) -> None:
        self._semantic_controls_row.set_visibility(
            self._state.mode == ClusterMode.SEMANTIC
        )

    async def _on_mode_change(self, e: Any) -> None:
        if not e.value:
            return
        self._state.set_mode(ClusterMode(e.value))
        self._sync_semantic_controls_visibility()
        await self._load_clusters()

    async def _on_toggle_cluster_sort(self) -> None:
        direction = self._state.toggle_cluster_sort_direction()
        primitives.set_button_icon(
            self._cluster_sort_btn,
            "arrow_upward" if direction == SortDirection.ASC else "arrow_downward",
        )
        await self._load_clusters()

    async def _on_clusters_prev(self) -> None:
        if self._state.cluster_pages.prev():
            await self._load_clusters()

    async def _on_clusters_next(self) -> None:
        self._state.cluster_pages.next()
        await self._load_clusters()

    def _on_config_changed(self, new_cfg: AppConfig, changed: frozenset[str]) -> None:
        if "storage" not in changed and "embedding" not in changed:
            return
        if self._cluster_container.is_deleted or self._cluster_modal.is_deleted:
            return
        db_changed = new_cfg.storage.db_path != self._active_db_path
        self._active_db_path = new_cfg.storage.db_path
        embedding_changed = (
            "embedding" in changed and self._state.mode == ClusterMode.SEMANTIC
        )
        if not self._state.sync_config(
            new_cfg, db_changed=db_changed or embedding_changed
        ):
            return
        if db_changed or embedding_changed:
            self._post_modal.close()
            self._cluster_modal.close()
            # On online embedding changes, config_tab runs background re-embedding and
            # notifies posts_changed upon completion to avoid concurrent re-embedding.
            if db_changed or self._ctx.offline:
                self._tasks.schedule(self._load_clusters())
        elif self._state.active_cluster is not None:
            self._tasks.schedule(
                self._cluster_modal.load_posts(self._state.active_cluster)
            )

    def _on_posts_changed(self) -> None:
        if self._cluster_container.is_deleted or self._cluster_modal.is_deleted:
            return
        self._tasks.schedule(self._refresh_after_mutation())


def build_insights_tab(ctx: AppContext) -> None:
    _InsightsTabController(ctx)
