from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from linkedin_post_studio.adapters.persistence.database import create_sqlite_connection
from linkedin_post_studio.adapters.persistence.sqlite_post_embedding_storage import (
    SQLitePostEmbeddingStorage,
)
from linkedin_post_studio.adapters.persistence.sqlite_post_storage import (
    SqlitePostStorage,
)
from linkedin_post_studio.adapters.persistence.sqllite_unit_of_work import (
    SqliteUnitOfWork,
)
from linkedin_post_studio.config import PersistenceSettings
from linkedin_post_studio.domain.embedding import EmbeddingGenerator
from linkedin_post_studio.domain.post import Post, PostEmbedding, PostOrigin, PostStatus
from linkedin_post_studio.domain.storage import PostGetQuery
from linkedin_post_studio.use_case.post_management.post_post_management_service import (
    PostStoreManagementService,
)


class _StubEmbeddingGenerator(EmbeddingGenerator):
    def generate(self, post: Post) -> PostEmbedding:
        now = datetime.now(UTC)
        return PostEmbedding(
            post_id=post.id,
            embedding_model="test-model",
            dimensions=4,
            vector=[0.25, 0.5, 0.75, 1.0],
            created_at=now,
            updated_at=now,
        )

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[0.25, 0.5, 0.75, 1.0] for _ in texts]


def _make_post(body: str) -> Post:
    now = datetime.now(UTC)
    return Post(
        id=uuid4(),
        body=body,
        hashtags=["ai"],
        created_at=now,
        updated_at=now,
        url=None,
        status=PostStatus.PUBLISHED,
        origin=PostOrigin.HUMAN,
    )


def test_file_db_enables_wal_and_busy_timeout(tmp_path: Path) -> None:
    db_path = tmp_path / "studio.db"
    conn = create_sqlite_connection(PersistenceSettings(db_path=db_path))
    try:
        journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        busy_timeout = conn.execute("PRAGMA busy_timeout;").fetchone()[0]
        assert str(journal_mode).lower() == "wal"
        assert int(busy_timeout) >= 10_000
    finally:
        conn.close()


def test_concurrent_reads_writes_and_batch_saves_never_lock(tmp_path: Path) -> None:
    db_path = tmp_path / "concurrent.db"
    conn = create_sqlite_connection(PersistenceSettings(db_path=db_path))
    try:
        storage = SqlitePostStorage(conn)
        emb_storage = SQLitePostEmbeddingStorage(conn)
        manager = PostStoreManagementService(
            embedding_generator=_StubEmbeddingGenerator(),
            unit_of_work=SqliteUnitOfWork(conn),
            post_storage=storage,
            embedding_storage=emb_storage,
        )

        # Seed initial posts atomically via save_posts
        initial = [_make_post(f"Initial post #{i}") for i in range(5)]
        assert manager.save_posts(initial) == 5

        def writer_worker(worker_id: int) -> None:
            for idx in range(10):
                post = _make_post(f"Writer {worker_id} post {idx}")
                manager.save_post(post)
                edited = post.model_copy(update={"body": f"Edited {worker_id}-{idx}"})
                manager.save_post(edited)

        def reader_worker() -> None:
            for _ in range(25):
                posts = storage.get_all(PostGetQuery(limit=50, page=1))
                assert len(posts) >= 5

        def reembed_worker() -> None:
            for _ in range(5):
                manager.reembed_stale_posts("test-model")

        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [
                pool.submit(writer_worker, 1),
                pool.submit(writer_worker, 2),
                pool.submit(reader_worker),
                pool.submit(reader_worker),
                pool.submit(reembed_worker),
            ]
            for fut in futures:
                fut.result()

        all_posts = storage.get_all(PostGetQuery(limit=100, page=1))
        assert len(all_posts) == 25
    finally:
        conn.close()
