from linkedin_post_studio.domain.insights import (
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
    normalize_hashtags,
)
from linkedin_post_studio.domain.storage import PostGetQuery


def test_normalize_hashtags_strips_hash_lowercases_and_deduplicates() -> None:
    assert normalize_hashtag("  #AI ") == "ai"
    assert normalize_hashtags(["#Python", "python", " #AI ", "", "  #  "]) == [
        "python",
        "ai",
    ]


def test_multi_value_filter_defaults_and_is_empty() -> None:
    empty: MultiValueFilter[str] = MultiValueFilter()
    assert empty.is_empty
    assert empty.match_mode == MatchMode.OR

    filled = MultiValueFilter(values=["ai", "ml"], match_mode=MatchMode.AND)
    assert not filled.is_empty
    assert filled.match_mode == MatchMode.AND


def test_post_get_query_and_cluster_query_defaults() -> None:
    post_query = PostGetQuery()
    assert post_query.sort_by == PostSortField.CREATED_AT
    assert post_query.sort_direction == SortDirection.DESC
    assert post_query.hashtags.is_empty

    cluster_query = ClusterQuery()
    assert cluster_query.mode == ClusterMode.HASHTAG
    assert cluster_query.sort_by == ClusterSortField.COUNT
    assert cluster_query.sort_direction == SortDirection.DESC

    cluster = TopicCluster(key="ai", label="#ai", count=5)
    assert cluster.mode == ClusterMode.HASHTAG
    assert cluster.score is None
