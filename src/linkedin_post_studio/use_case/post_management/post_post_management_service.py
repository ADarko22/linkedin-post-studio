from collections.abc import Sequence
from types import TracebackType
from typing import Protocol, Self
from uuid import UUID

from linkedin_post_studio.domain.embedding import EmbeddingGenerator
from linkedin_post_studio.domain.post import Post
from linkedin_post_studio.domain.storage import PostEmbeddingStorage, PostStorage


class UnitOfWork(Protocol):
    """
    Unit of Work object to coordinate a logical group of database changes: an "all-or-nothing" batch of work
    controls when those changes are committed (made permanent) or rolled back (discarded).

    Defined as a Context manager Protocol in order to be used in a with statement, and achieve atomic execution.
    The __enter__ and __exit__ are dunder (double-underscore) magic methods that define the context manager protocol.
    """

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool | None: ...


class PostStoreManagementService:
    """
    Use Case responsible for the atomicity of writes on PostStorage and PostEmbeddingStorage:
    updates to the posts and post_embeddings tables must happen as a single unit of work.
    """

    def __init__(
        self,
        embedding_generator: EmbeddingGenerator,
        unit_of_work: UnitOfWork,
        post_storage: PostStorage,
        embedding_storage: PostEmbeddingStorage,
    ):
        self._embedding_generator = embedding_generator
        self._unit_of_work = unit_of_work
        self._post_storage = post_storage
        self._embedding_storage = embedding_storage

    def save_post(self, post: Post):
        post_embedding = self._embedding_generator.generate(post)

        with self._unit_of_work:
            self._post_storage.save(post)
            self._embedding_storage.save(post_embedding)

    def save_posts(self, posts: Sequence[Post]) -> int:
        """Generate embeddings outside the transaction, then persist all posts atomically."""
        if not posts:
            return 0
        pairs = [(post, self._embedding_generator.generate(post)) for post in posts]
        with self._unit_of_work:
            for post, post_embedding in pairs:
                self._post_storage.save(post)
                self._embedding_storage.save(post_embedding)
        return len(pairs)

    def delete_post(self, post_id: UUID):
        with self._unit_of_work:
            self._embedding_storage.delete(post_id)
            self._post_storage.delete(post_id)

    def reembed_stale_posts(self, embedding_model: str) -> int:
        """Generate and save embeddings for posts missing or mismatched with embedding_model."""
        stale = self._embedding_storage.get_posts_needing_embedding(embedding_model)
        if not stale:
            return 0
        embeddings = [self._embedding_generator.generate(post) for post in stale]
        with self._unit_of_work:
            for post_embedding in embeddings:
                self._embedding_storage.save(post_embedding)
        return len(embeddings)
