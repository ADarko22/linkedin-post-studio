from typing import Protocol
from uuid import UUID

from linkedin_post_studio.domain.insights import ClusterQuery, TopicCluster
from linkedin_post_studio.domain.post import (
    Post,
    PostEmbedding,
)
from linkedin_post_studio.domain.query import HashtagQuery, PostGetQuery


class PostStorage(Protocol):
    def save(self, post: Post) -> None: ...

    def delete(self, post_id: UUID) -> None: ...

    def get(self, post_id: UUID) -> Post | None: ...

    def get_all(self, query: PostGetQuery) -> list[Post]: ...

    def get_clusters(self, query: ClusterQuery) -> list[TopicCluster]: ...

    def get_hashtags(self, query: HashtagQuery) -> list[str]: ...


class PostEmbeddingStorage(Protocol):
    def save(self, post_embedding: PostEmbedding) -> None: ...

    def delete(self, post_id: UUID) -> None: ...

    def get(self, post_id: UUID) -> PostEmbedding | None: ...

    def get_posts_with_embeddings(
        self, query: ClusterQuery, *, embedding_model: str | None = None
    ) -> list[tuple[Post, list[float]]]: ...

    def get_posts_needing_embedding(self, embedding_model: str) -> list[Post]: ...
