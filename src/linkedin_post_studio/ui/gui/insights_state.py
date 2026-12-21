from __future__ import annotations

from linkedin_post_studio.config import AppConfig
from linkedin_post_studio.domain.insights import (
    DEFAULT_MIN_CLUSTER_SIZE,
    DEFAULT_SIMILARITY_THRESHOLD,
    ClusterMode,
    ClusterQuery,
    TopicCluster,
)
from linkedin_post_studio.domain.query import (
    ClusterSortField,
    MatchMode,
    MultiValueFilter,
    PostSortField,
    SortDirection,
    normalize_hashtag,
)
from linkedin_post_studio.domain.storage import PostGetQuery
from linkedin_post_studio.ui.gui.helpers import PageCursor, PostFilterValues

DEFAULT_CLUSTER_PAGE_SIZE = 30
DEFAULT_CLUSTER_POSTS_PAGE_SIZE = 20


class InsightsState:
    def __init__(
        self,
        *,
        mode: ClusterMode = ClusterMode.HASHTAG,
        filters: PostFilterValues | None = None,
        cluster_sort_by: ClusterSortField = ClusterSortField.COUNT,
        cluster_sort_direction: SortDirection = SortDirection.DESC,
        cluster_limit: int = DEFAULT_CLUSTER_PAGE_SIZE,
        cluster_page: int = 1,
        cluster_posts_limit: int = DEFAULT_CLUSTER_POSTS_PAGE_SIZE,
        cluster_posts_page: int = 1,
        active_cluster: TopicCluster | None = None,
        similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
        min_cluster_size: int = DEFAULT_MIN_CLUSTER_SIZE,
    ) -> None:
        self.mode = mode
        self.filters = filters if filters is not None else PostFilterValues()
        self.cluster_sort_by = cluster_sort_by
        self.cluster_sort_direction = cluster_sort_direction
        self._cluster_pagination = PageCursor(limit=cluster_limit, page=cluster_page)
        self._posts_pagination = PageCursor(
            limit=cluster_posts_limit, page=cluster_posts_page
        )
        self.active_cluster = active_cluster
        self.similarity_threshold = similarity_threshold
        self.min_cluster_size = min_cluster_size

    @property
    def cluster_limit(self) -> int:
        return self._cluster_pagination.limit

    @cluster_limit.setter
    def cluster_limit(self, value: int) -> None:
        self._cluster_pagination.limit = value

    @property
    def cluster_page(self) -> int:
        return self._cluster_pagination.page

    @cluster_page.setter
    def cluster_page(self, value: int) -> None:
        self._cluster_pagination.page = value

    @property
    def cluster_posts_limit(self) -> int:
        return self._posts_pagination.limit

    @cluster_posts_limit.setter
    def cluster_posts_limit(self, value: int) -> None:
        self._posts_pagination.limit = value

    @property
    def cluster_posts_page(self) -> int:
        return self._posts_pagination.page

    @cluster_posts_page.setter
    def cluster_posts_page(self, value: int) -> None:
        self._posts_pagination.page = value

    def set_mode(self, mode: ClusterMode) -> None:
        self.mode = mode
        self._cluster_pagination.reset()

    def set_semantic_params(
        self,
        *,
        similarity_threshold: float | None = None,
        min_cluster_size: int | None = None,
    ) -> None:
        if similarity_threshold is not None:
            self.similarity_threshold = round(float(similarity_threshold), 2)
        if min_cluster_size is not None:
            self.min_cluster_size = max(2, int(min_cluster_size))
        self._cluster_pagination.reset()

    def reset_semantic_params(self) -> None:
        self.similarity_threshold = DEFAULT_SIMILARITY_THRESHOLD
        self.min_cluster_size = DEFAULT_MIN_CLUSTER_SIZE
        self._cluster_pagination.reset()

    def toggle_cluster_sort_direction(self) -> SortDirection:
        self.cluster_sort_direction = (
            SortDirection.ASC
            if self.cluster_sort_direction == SortDirection.DESC
            else SortDirection.DESC
        )
        self._cluster_pagination.reset()
        return self.cluster_sort_direction

    def reset_cluster_page(self) -> None:
        self._cluster_pagination.reset()

    def can_go_prev_clusters(self) -> bool:
        return self._cluster_pagination.can_go_prev()

    def can_go_next_clusters(self, current_result_count: int) -> bool:
        return self._cluster_pagination.can_go_next(current_result_count)

    def prev_cluster_page(self) -> bool:
        return self._cluster_pagination.prev()

    def next_cluster_page(self) -> None:
        self._cluster_pagination.next()

    def reset_cluster_posts_page(self) -> None:
        self._posts_pagination.reset()

    def can_go_prev_cluster_posts(self) -> bool:
        return self._posts_pagination.can_go_prev()

    def can_go_next_cluster_posts(self, current_result_count: int) -> bool:
        return self._posts_pagination.can_go_next(current_result_count)

    def prev_cluster_posts_page(self) -> bool:
        return self._posts_pagination.prev()

    def next_cluster_posts_page(self) -> None:
        self._posts_pagination.next()

    def sync_config(self, cfg: AppConfig, *, db_changed: bool = False) -> bool:
        """Apply updated storage config; return True when view data needs refreshing."""
        new_limit = max(1, int(cfg.storage.post_get_all_page_size))
        limit_changed = new_limit != self.cluster_posts_limit
        if not limit_changed and not db_changed:
            return False
        self.cluster_posts_limit = new_limit
        self.reset_cluster_posts_page()
        if db_changed:
            self.reset_cluster_page()
            self.active_cluster = None
        return True

    def build_cluster_query(self) -> ClusterQuery:
        created_from, created_to = self.filters.to_date_bounds()
        return ClusterQuery(
            mode=self.mode,
            origins=list(self.filters.origins),
            statuses=list(self.filters.statuses),
            created_from=created_from,
            created_to=created_to,
            sort_by=self.cluster_sort_by,
            sort_direction=self.cluster_sort_direction,
            limit=self.cluster_limit,
            page=self.cluster_page,
            similarity_threshold=self.similarity_threshold,
            min_cluster_size=self.min_cluster_size,
        )

    def build_cluster_posts_query(self, cluster: TopicCluster) -> PostGetQuery:
        if cluster.mode == ClusterMode.SEMANTIC:
            return PostGetQuery(
                post_ids=list(cluster.post_ids),
                sort_by=PostSortField.CREATED_AT,
                sort_direction=SortDirection.DESC,
                limit=self.cluster_posts_limit,
                page=self.cluster_posts_page,
            )

        created_from, created_to = self.filters.to_date_bounds()
        return PostGetQuery(
            origins=list(self.filters.origins),
            statuses=list(self.filters.statuses),
            hashtags=MultiValueFilter(
                values=[normalize_hashtag(cluster.key)],
                match_mode=MatchMode.OR,
            ),
            created_from=created_from,
            created_to=created_to,
            sort_by=PostSortField.CREATED_AT,
            sort_direction=SortDirection.DESC,
            limit=self.cluster_posts_limit,
            page=self.cluster_posts_page,
        )
