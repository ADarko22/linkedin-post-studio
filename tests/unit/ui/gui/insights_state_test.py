from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from linkedin_post_studio.config import AppConfig, PersistenceSettings
from linkedin_post_studio.domain.insights import (
    DEFAULT_MIN_CLUSTER_SIZE,
    DEFAULT_SIMILARITY_THRESHOLD,
    ClusterMode,
    TopicCluster,
)
from linkedin_post_studio.domain.post import PostOrigin, PostStatus
from linkedin_post_studio.domain.query import MatchMode, SortDirection
from linkedin_post_studio.ui.gui.helpers import PostFilterValues
from linkedin_post_studio.ui.gui.insights_state import InsightsState


def test_insights_state_defaults_and_queries() -> None:
    state = InsightsState(
        filters=PostFilterValues(
            origins=[PostOrigin.HUMAN],
            statuses=[PostStatus.PUBLISHED],
            date_from="2026-01-01",
            date_to="2026-01-31",
        )
    )
    cluster_query = state.build_cluster_query()

    assert cluster_query.mode == ClusterMode.HASHTAG
    assert cluster_query.sort_direction == SortDirection.DESC
    assert cluster_query.page == 1
    assert cluster_query.origins == [PostOrigin.HUMAN]
    assert cluster_query.statuses == [PostStatus.PUBLISHED]
    assert cluster_query.created_from == datetime(2026, 1, 1, tzinfo=UTC)
    assert cluster_query.created_to == datetime(
        2026, 1, 31, 23, 59, 59, 999999, tzinfo=UTC
    )


def test_sort_toggle_resets_cluster_page() -> None:
    state = InsightsState(cluster_page=2)

    assert state.toggle_cluster_sort_direction() == SortDirection.ASC
    assert state.cluster_pages.page == 1
    assert state.build_cluster_query().sort_direction == SortDirection.ASC

    state.cluster_pages.next()
    state.set_mode(ClusterMode.SEMANTIC)
    assert state.mode == ClusterMode.SEMANTIC
    assert state.cluster_pages.page == 1


def test_cluster_and_cluster_posts_pagination() -> None:
    state = InsightsState(cluster_limit=10, cluster_posts_limit=5)

    assert not state.cluster_pages.can_go_prev()
    assert not state.cluster_pages.prev()
    assert not state.cluster_pages.can_go_next(9)
    assert state.cluster_pages.can_go_next(10)

    state.cluster_pages.next()
    assert state.cluster_pages.page == 2
    assert state.cluster_pages.can_go_prev()
    assert state.cluster_pages.prev()
    assert state.cluster_pages.page == 1

    assert not state.posts_pages.can_go_prev()
    assert not state.posts_pages.prev()
    assert state.posts_pages.can_go_next(5)
    state.posts_pages.next()
    assert state.posts_pages.page == 2
    assert state.posts_pages.prev()
    assert state.posts_pages.page == 1
    state.posts_pages.next()
    state.posts_pages.reset()
    assert state.posts_pages.page == 1


def test_build_cluster_posts_query_propagates_filters_and_normalizes_key() -> None:
    state = InsightsState(
        filters=PostFilterValues(
            origins=[PostOrigin.AI_EDIT],
            statuses=[PostStatus.DRAFT],
            date_from="2026-02-01",
            date_to="2026-02-10",
        ),
        cluster_posts_limit=15,
        cluster_posts_page=2,
    )
    cluster = TopicCluster(
        key="#GenAI", label="#GenAI", count=3, mode=ClusterMode.HASHTAG
    )
    query = state.build_cluster_posts_query(cluster)
    assert query.post_ids == []
    assert query.hashtags.values == ["genai"]
    assert query.hashtags.match_mode == MatchMode.OR
    assert query.origins == [PostOrigin.AI_EDIT]
    assert query.statuses == [PostStatus.DRAFT]
    assert query.created_from == datetime(2026, 2, 1, tzinfo=UTC)
    assert query.created_to == datetime(2026, 2, 10, 23, 59, 59, 999999, tzinfo=UTC)
    assert query.limit == 15
    assert query.page == 2


def test_build_cluster_posts_query_for_semantic_cluster_uses_post_ids() -> None:
    ids = (UUID(int=1), UUID(int=2))
    state = InsightsState(
        mode=ClusterMode.SEMANTIC,
        cluster_posts_limit=10,
        cluster_posts_page=2,
    )
    cluster = TopicCluster(
        key="semantic:00000001",
        label="AI Agents",
        count=2,
        mode=ClusterMode.SEMANTIC,
        score=0.88,
        post_ids=ids,
    )
    query = state.build_cluster_posts_query(cluster)
    assert query.post_ids == list(ids)
    assert query.hashtags.values == []
    assert query.limit == 10
    assert query.page == 2


def test_insights_state_sync_config_handles_page_size_and_db_change() -> None:
    cluster = TopicCluster(key="python", label="#python", count=5)
    state = InsightsState(
        cluster_page=3,
        cluster_posts_limit=10,
        cluster_posts_page=2,
        active_cluster=cluster,
    )

    same_cfg = AppConfig(storage=PersistenceSettings(post_get_all_page_size=10))
    assert state.sync_config(same_cfg) is False
    assert state.cluster_pages.page == 3
    assert state.posts_pages.limit == 10
    assert state.posts_pages.page == 2
    assert state.active_cluster == cluster

    resized_cfg = AppConfig(storage=PersistenceSettings(post_get_all_page_size=25))
    assert state.sync_config(resized_cfg) is True
    assert state.posts_pages.limit == 25
    assert state.posts_pages.page == 1
    assert state.cluster_pages.page == 3
    assert state.active_cluster == cluster

    state.posts_pages.next()
    assert state.posts_pages.page == 2
    assert state.sync_config(resized_cfg, db_changed=True) is True
    assert state.cluster_pages.page == 1
    assert state.posts_pages.page == 1
    assert state.active_cluster is None
    assert state.posts_pages.limit == 25


def test_insights_state_semantic_params_update_and_reset_page() -> None:
    state = InsightsState(mode=ClusterMode.SEMANTIC, cluster_page=3)
    assert state.similarity_threshold == DEFAULT_SIMILARITY_THRESHOLD
    assert state.min_cluster_size == DEFAULT_MIN_CLUSTER_SIZE

    state.set_semantic_params(similarity_threshold=0.35, min_cluster_size=3)
    assert state.cluster_pages.page == 1
    query = state.build_cluster_query()
    assert query.similarity_threshold == 0.35
    assert query.min_cluster_size == 3

    state.cluster_pages.next()
    state.reset_semantic_params()
    assert state.cluster_pages.page == 1
    reset_query = state.build_cluster_query()
    assert reset_query.similarity_threshold == DEFAULT_SIMILARITY_THRESHOLD
    assert reset_query.min_cluster_size == DEFAULT_MIN_CLUSTER_SIZE
