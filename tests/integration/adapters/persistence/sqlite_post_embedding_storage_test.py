from sqlite3 import IntegrityError

import pytest


def test_save_post_embedding_violates_fk(
    sample_embedding, in_memory_embedding_storage
) -> None:
    post_embedding = in_memory_embedding_storage.get(sample_embedding.post_id)
    assert post_embedding is None

    with pytest.raises(IntegrityError):
        in_memory_embedding_storage.save(sample_embedding)


def test_save_and_get_post_embedding(
    sample_post, in_memory_post_storage, sample_embedding, in_memory_embedding_storage
) -> None:
    # post must exist to satisfy the FK Constraint
    in_memory_post_storage.save(sample_post)

    post_embedding = in_memory_embedding_storage.get(sample_embedding.post_id)
    assert post_embedding is None

    in_memory_embedding_storage.save(sample_embedding)
    post_embedding = in_memory_embedding_storage.get(sample_embedding.post_id)
    assert post_embedding == sample_embedding


def test_delete_post_embedding(
    sample_post, in_memory_post_storage, sample_embedding, in_memory_embedding_storage
) -> None:
    # post must exist to satisfy the FK Constraint
    in_memory_post_storage.save(sample_post)

    in_memory_embedding_storage.save(sample_embedding)
    post_embedding = in_memory_embedding_storage.get(sample_embedding.post_id)
    assert post_embedding == sample_embedding

    in_memory_embedding_storage.delete(sample_embedding.post_id)
    post_embedding = in_memory_embedding_storage.get(sample_embedding.post_id)
    assert post_embedding is None


def test_post_delete_fails_due_to_fk_constraint_on_post_embedding(
    sample_post, in_memory_post_storage, sample_embedding, in_memory_embedding_storage
) -> None:
    # post must exist to satisfy the FK Constraint
    in_memory_post_storage.save(sample_post)

    in_memory_embedding_storage.save(sample_embedding)
    post_embedding = in_memory_embedding_storage.get(sample_embedding.post_id)
    assert post_embedding == sample_embedding

    with pytest.raises(IntegrityError):
        in_memory_post_storage.delete(sample_post.id)


def test_get_posts_with_embeddings_filters_by_query_and_model(
    post_factory, in_memory_post_storage, in_memory_embedding_storage
) -> None:
    from datetime import UTC, datetime

    from linkedin_post_studio.domain.insights import ClusterMode, ClusterQuery
    from linkedin_post_studio.domain.post import (
        PostEmbedding,
        PostOrigin,
        PostStatus,
    )

    t1 = datetime(2026, 1, 10, tzinfo=UTC)
    t2 = datetime(2026, 1, 20, tzinfo=UTC)
    t3 = datetime(2026, 2, 10, tzinfo=UTC)

    p_match = post_factory(
        origin=PostOrigin.HUMAN,
        status=PostStatus.PUBLISHED,
        created_at=t2,
        updated_at=t2,
    )
    p_other_model = post_factory(
        origin=PostOrigin.HUMAN,
        status=PostStatus.PUBLISHED,
        created_at=t2,
        updated_at=t2,
    )
    p_draft = post_factory(
        origin=PostOrigin.AI_DRAFT,
        status=PostStatus.DRAFT,
        created_at=t2,
        updated_at=t2,
    )
    p_unembedded = post_factory(
        origin=PostOrigin.HUMAN,
        status=PostStatus.PUBLISHED,
        created_at=t2,
        updated_at=t2,
    )
    p_out_of_range = post_factory(
        origin=PostOrigin.HUMAN,
        status=PostStatus.PUBLISHED,
        created_at=t3,
        updated_at=t3,
    )

    for post in (p_match, p_other_model, p_draft, p_unembedded, p_out_of_range):
        in_memory_post_storage.save(post)

    in_memory_embedding_storage.save(
        PostEmbedding(
            post_id=p_match.id,
            embedding_model="model-a",
            dimensions=3,
            vector=[1.0, 0.0, 0.0],
            created_at=t2,
            updated_at=t2,
        )
    )
    in_memory_embedding_storage.save(
        PostEmbedding(
            post_id=p_other_model.id,
            embedding_model="model-b",
            dimensions=3,
            vector=[0.0, 1.0, 0.0],
            created_at=t2,
            updated_at=t2,
        )
    )
    in_memory_embedding_storage.save(
        PostEmbedding(
            post_id=p_draft.id,
            embedding_model="model-a",
            dimensions=3,
            vector=[0.0, 0.0, 1.0],
            created_at=t2,
            updated_at=t2,
        )
    )
    in_memory_embedding_storage.save(
        PostEmbedding(
            post_id=p_out_of_range.id,
            embedding_model="model-a",
            dimensions=3,
            vector=[0.5, 0.5, 0.0],
            created_at=t3,
            updated_at=t3,
        )
    )

    rows = in_memory_embedding_storage.get_posts_with_embeddings(
        ClusterQuery(
            mode=ClusterMode.SEMANTIC,
            origins=[PostOrigin.HUMAN],
            statuses=[PostStatus.PUBLISHED],
            created_from=t1,
            created_to=t2,
        ),
        embedding_model="model-a",
    )

    assert len(rows) == 1
    post, vector = rows[0]
    assert post.id == p_match.id
    assert vector == pytest.approx([1.0, 0.0, 0.0])


def test_get_posts_needing_embedding_returns_missing_and_mismatched_models(
    post_factory, in_memory_post_storage, in_memory_embedding_storage
) -> None:
    from datetime import UTC, datetime

    from linkedin_post_studio.domain.post import PostEmbedding

    now = datetime(2026, 3, 1, tzinfo=UTC)
    p_current = post_factory(created_at=now, updated_at=now)
    p_stale = post_factory(created_at=now, updated_at=now)
    p_missing = post_factory(created_at=now, updated_at=now)

    for post in (p_current, p_stale, p_missing):
        in_memory_post_storage.save(post)

    in_memory_embedding_storage.save(
        PostEmbedding(
            post_id=p_current.id,
            embedding_model="model-current",
            dimensions=2,
            vector=[1.0, 0.0],
            created_at=now,
            updated_at=now,
        )
    )
    in_memory_embedding_storage.save(
        PostEmbedding(
            post_id=p_stale.id,
            embedding_model="model-old",
            dimensions=3,
            vector=[1.0, 0.0, 0.0],
            created_at=now,
            updated_at=now,
        )
    )

    needing = in_memory_embedding_storage.get_posts_needing_embedding("model-current")
    assert {post.id for post in needing} == {p_stale.id, p_missing.id}
