from __future__ import annotations

import threading
from typing import Any

import numpy as np
import numpy.typing as npt

from linkedin_post_studio.domain.embedding import EmbeddingGenerator
from linkedin_post_studio.domain.insights import (
    ClusterMode,
    ClusterQuery,
    TopicCluster,
)
from linkedin_post_studio.domain.query import ClusterSortField, SortDirection
from linkedin_post_studio.domain.storage import PostEmbeddingStorage, PostStorage
from linkedin_post_studio.use_case.insights.semantic_clustering import (
    cluster_posts_semantically,
)


def _sort_clusters(
    clusters: list[TopicCluster], query: ClusterQuery
) -> list[TopicCluster]:
    reverse = query.sort_direction == SortDirection.DESC
    if query.sort_by == ClusterSortField.LABEL:
        return sorted(clusters, key=lambda c: c.label.lower(), reverse=reverse)

    # Sort by count in the requested direction while keeping label tie-breaking ascending.
    return sorted(
        clusters,
        key=lambda c: (-c.count if reverse else c.count, c.label.lower()),
    )


class InsightsService:
    """Computes hashtag and local semantic topic clusters for the post archive."""

    def __init__(
        self,
        post_storage: PostStorage,
        embedding_storage: PostEmbeddingStorage,
        *,
        embedding_model: str | None = None,
        embedding_generator: EmbeddingGenerator | None = None,
    ) -> None:
        self._post_storage = post_storage
        self._embedding_storage = embedding_storage
        self._embedding_model = embedding_model
        self._embedding_generator = embedding_generator
        self._cache_lock = threading.Lock()
        self._cluster_cache: dict[tuple[Any, ...], list[TopicCluster]] = {}
        self._phrase_vector_cache: dict[str, npt.NDArray[np.float64]] = {}

    @staticmethod
    def _semantic_cache_key(query: ClusterQuery) -> tuple[Any, ...]:
        return (
            tuple(query.origins),
            tuple(query.statuses),
            query.created_from,
            query.created_to,
            query.similarity_threshold,
            query.min_cluster_size,
        )

    def has_cached_clusters(self, query: ClusterQuery) -> bool:
        if query.mode != ClusterMode.SEMANTIC:
            return True
        with self._cache_lock:
            return self._semantic_cache_key(query) in self._cluster_cache

    def invalidate_cache(self) -> None:
        """Clear cached semantic cluster results (e.g. after posts are added, edited, or deleted)."""
        with self._cache_lock:
            self._cluster_cache.clear()

    def count_stale_embeddings(self) -> int:
        if not self._embedding_model:
            return 0
        return len(
            self._embedding_storage.get_posts_needing_embedding(self._embedding_model)
        )

    def get_clusters(self, query: ClusterQuery) -> list[TopicCluster]:
        if query.mode == ClusterMode.HASHTAG:
            return self._post_storage.get_clusters(query)

        if query.limit < 1 or query.page < 1:
            raise ValueError("limit or page must be positive")

        cache_key = self._semantic_cache_key(query)
        with self._cache_lock:
            cached = self._cluster_cache.get(cache_key)
        if cached is not None:
            clusters = cached
        else:
            posts_with_embeddings = self._embedding_storage.get_posts_with_embeddings(
                query, embedding_model=self._embedding_model
            )
            with self._cache_lock:
                phrase_cache = dict(self._phrase_vector_cache)
            clusters = cluster_posts_semantically(
                posts_with_embeddings,
                embedding_generator=self._embedding_generator,
                similarity_threshold=query.similarity_threshold,
                min_cluster_size=query.min_cluster_size,
                phrase_vector_cache=phrase_cache,
            )
            with self._cache_lock:
                self._phrase_vector_cache = phrase_cache
                self._cluster_cache[cache_key] = clusters

        ordered = _sort_clusters(clusters, query)
        start = (query.page - 1) * query.limit
        return ordered[start : start + query.limit]
