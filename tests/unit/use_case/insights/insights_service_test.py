from __future__ import annotations

from uuid import UUID

import pytest

from linkedin_post_studio.domain.insights import (
    ClusterMode,
    ClusterQuery,
    TopicCluster,
)
from linkedin_post_studio.domain.post import Post, PostEmbedding
from linkedin_post_studio.domain.query import (
    ClusterSortField,
    HashtagQuery,
    PostGetQuery,
    SortDirection,
)
from linkedin_post_studio.use_case.insights.insights_service import InsightsService


class _FakePostStorage:
    def __init__(self, clusters: list[TopicCluster]) -> None:
        self._clusters = clusters
        self.received_queries: list[ClusterQuery] = []

    def save(self, post: Post) -> None:
        raise NotImplementedError

    def delete(self, post_id: UUID) -> None:
        raise NotImplementedError

    def get(self, post_id: UUID) -> Post | None:
        raise NotImplementedError

    def get_all(self, query: PostGetQuery) -> list[Post]:
        raise NotImplementedError

    def get_clusters(self, query: ClusterQuery) -> list[TopicCluster]:
        self.received_queries.append(query)
        return list(self._clusters)

    def get_hashtags(self, query: HashtagQuery) -> list[str]:
        raise NotImplementedError


class _FakeEmbeddingStorage:
    def __init__(
        self,
        rows: list[tuple[Post, list[float]]],
        stale: list[Post] | None = None,
    ) -> None:
        self._rows = rows
        self._stale = stale or []
        self.calls: list[tuple[ClusterQuery, str | None]] = []

    def save(self, post_embedding: PostEmbedding) -> None:
        raise NotImplementedError

    def delete(self, post_id: UUID) -> None:
        raise NotImplementedError

    def get(self, post_id: UUID) -> PostEmbedding | None:
        raise NotImplementedError

    def get_posts_with_embeddings(
        self, query: ClusterQuery, *, embedding_model: str | None = None
    ) -> list[tuple[Post, list[float]]]:
        self.calls.append((query, embedding_model))
        return list(self._rows)

    def get_posts_needing_embedding(self, embedding_model: str) -> list[Post]:
        return list(self._stale)


def test_insights_service_dispatches_hashtag_mode_to_post_storage() -> None:
    expected = [TopicCluster(key="ai", label="#ai", count=4, mode=ClusterMode.HASHTAG)]
    post_storage = _FakePostStorage(expected)
    embedding_storage = _FakeEmbeddingStorage([])
    service = InsightsService(
        post_storage=post_storage,
        embedding_storage=embedding_storage,
        embedding_model="bge-base",
    )

    query = ClusterQuery(mode=ClusterMode.HASHTAG, limit=10, page=1)
    result = service.get_clusters(query)

    assert result == expected
    assert post_storage.received_queries == [query]
    assert embedding_storage.calls == []


def test_insights_service_semantic_mode_sorts_and_paginates(post_factory) -> None:
    rows = [
        (post_factory(body="Zebra analytics and zebra dashboards."), [1.0, 0.0, 0.0]),
        (post_factory(body="Zebra dashboards for teams."), [0.99, 0.05, 0.0]),
        (post_factory(body="Zebra metrics in practice."), [0.98, 0.08, 0.0]),
        (post_factory(body="Alpha compilers and alpha runtimes."), [0.0, 1.0, 0.0]),
        (post_factory(body="Alpha runtimes performance."), [0.05, 0.99, 0.0]),
        (post_factory(body="Middle databases and middle indexes."), [0.0, 0.0, 1.0]),
        (post_factory(body="Middle indexes tuning."), [0.0, 0.05, 0.99]),
    ]
    post_storage = _FakePostStorage([])
    embedding_storage = _FakeEmbeddingStorage(rows)
    service = InsightsService(
        post_storage=post_storage,
        embedding_storage=embedding_storage,
        embedding_model="bge-base",
    )

    by_count_desc = service.get_clusters(
        ClusterQuery(
            mode=ClusterMode.SEMANTIC,
            sort_by=ClusterSortField.COUNT,
            sort_direction=SortDirection.DESC,
            limit=2,
            page=1,
        )
    )
    assert len(embedding_storage.calls) == 1
    # Re-querying with different sort/page hits the semantic cache without re-fetching storage.
    _ = service.get_clusters(
        ClusterQuery(
            mode=ClusterMode.SEMANTIC,
            sort_by=ClusterSortField.LABEL,
            sort_direction=SortDirection.ASC,
            limit=2,
            page=2,
        )
    )
    assert len(embedding_storage.calls) == 1
    # Invalidating the cache forces recomputation on the next call.
    service.invalidate_cache()
    _ = service.get_clusters(
        ClusterQuery(
            mode=ClusterMode.SEMANTIC,
            sort_by=ClusterSortField.COUNT,
            sort_direction=SortDirection.DESC,
            limit=2,
            page=1,
        )
    )
    assert len(embedding_storage.calls) == 2
    assert len(by_count_desc) == 2
    assert by_count_desc[0].count == 3
    assert embedding_storage.calls[0][1] == "bge-base"

    page_2 = service.get_clusters(
        ClusterQuery(
            mode=ClusterMode.SEMANTIC,
            sort_by=ClusterSortField.COUNT,
            sort_direction=SortDirection.DESC,
            limit=2,
            page=2,
        )
    )
    assert len(page_2) == 1
    assert page_2[0].count == 2

    by_label_asc = service.get_clusters(
        ClusterQuery(
            mode=ClusterMode.SEMANTIC,
            sort_by=ClusterSortField.LABEL,
            sort_direction=SortDirection.ASC,
            limit=10,
            page=1,
        )
    )
    labels = [c.label.lower() for c in by_label_asc]
    assert labels == sorted(labels)

    by_label_desc = service.get_clusters(
        ClusterQuery(
            mode=ClusterMode.SEMANTIC,
            sort_by=ClusterSortField.LABEL,
            sort_direction=SortDirection.DESC,
            limit=10,
            page=1,
        )
    )
    assert [c.label for c in by_label_desc] == list(
        reversed([c.label for c in by_label_asc])
    )


def test_insights_service_semantic_mode_validates_pagination() -> None:
    service = InsightsService(
        post_storage=_FakePostStorage([]),
        embedding_storage=_FakeEmbeddingStorage([]),
        embedding_model="bge-base",
    )

    with pytest.raises(ValueError, match="positive"):
        service.get_clusters(ClusterQuery(mode=ClusterMode.SEMANTIC, limit=0))

    with pytest.raises(ValueError, match="positive"):
        service.get_clusters(ClusterQuery(mode=ClusterMode.SEMANTIC, page=0))


def test_insights_service_counts_stale_embeddings_and_forwards_cluster_params(
    post_factory,
) -> None:
    stale_post = post_factory(body="Stale post")
    rows = [
        (post_factory(body="Topic A one"), [1.0, 0.0, 0.0]),
        (post_factory(body="Topic A two"), [0.99, 0.05, 0.0]),
        (post_factory(body="Topic B one"), [0.0, 1.0, 0.0]),
        (post_factory(body="Topic B two"), [0.05, 0.99, 0.0]),
    ]
    service = InsightsService(
        post_storage=_FakePostStorage([]),
        embedding_storage=_FakeEmbeddingStorage(rows, stale=[stale_post]),
        embedding_model="bge-base",
    )

    assert service.count_stale_embeddings() == 1
    # Raising min_cluster_size to 3 filters out both 2-post clusters.
    assert (
        service.get_clusters(
            ClusterQuery(mode=ClusterMode.SEMANTIC, min_cluster_size=3)
        )
        == []
    )
