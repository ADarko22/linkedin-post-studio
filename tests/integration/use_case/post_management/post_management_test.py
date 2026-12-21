import pytest

from linkedin_post_studio.use_case.post_management.post_post_management_service import (
    PostStoreManagementService,
)


def test_save_post_rolls_back_when_embedding_save_fails(
    sample_post,
    mock_embedding_generator,
    unit_of_work,
    in_memory_post_storage,
    in_memory_embedding_storage,
    failing_embedding_storage,
) -> None:
    # When an error occurs while saving post and its generated post embedding
    service = PostStoreManagementService(
        embedding_generator=mock_embedding_generator,
        unit_of_work=unit_of_work,
        post_storage=in_memory_post_storage,
        embedding_storage=failing_embedding_storage,
    )
    with pytest.raises(RuntimeError):
        service.save_post(sample_post)

    # Then no partial state is left: neither post nor the post embedding are saved. Atomic rollback
    assert in_memory_post_storage.get(sample_post.id) is None
    assert in_memory_embedding_storage.get(sample_post.id) is None


def test_save_post_successfully_saves_both_post_and_embedding(
    sample_post,
    mock_embedding_generator,
    unit_of_work,
    in_memory_post_storage,
    in_memory_embedding_storage,
) -> None:
    sample_embedding = mock_embedding_generator.generate(sample_post)
    # when successfully saving post and its generated post embedding
    service = PostStoreManagementService(
        embedding_generator=mock_embedding_generator,
        unit_of_work=unit_of_work,
        post_storage=in_memory_post_storage,
        embedding_storage=in_memory_embedding_storage,
    )

    service.save_post(sample_post)

    # Both post and post embedding are saved: Atomic commit
    assert in_memory_post_storage.get(sample_post.id) == sample_post
    assert in_memory_embedding_storage.get(sample_post.id) == sample_embedding


def test_delete_post_rolls_back_when_embedding_delete_fails(
    sample_post,
    mock_embedding_generator,
    unit_of_work,
    in_memory_post_storage,
    in_memory_embedding_storage,
    failing_embedding_storage,
) -> None:
    # Given a post and its post embeddings stored
    sample_embedding = mock_embedding_generator.generate(sample_post)
    with unit_of_work:
        in_memory_post_storage.save(sample_post)
        in_memory_embedding_storage.save(sample_embedding)

    assert in_memory_post_storage.get(sample_post.id) == sample_post
    assert in_memory_embedding_storage.get(sample_post.id) == sample_embedding

    # when an error occurs while deleting the post via the PostStoreManagementService
    service = PostStoreManagementService(
        embedding_generator=mock_embedding_generator,
        unit_of_work=unit_of_work,
        post_storage=in_memory_post_storage,
        embedding_storage=failing_embedding_storage,
    )
    with pytest.raises(RuntimeError):
        service.delete_post(sample_post.id)

    # Then no partial state is left: neither post nor the post embedding are deleted. Atomic rollback
    assert in_memory_post_storage.get(sample_post.id) == sample_post
    assert in_memory_embedding_storage.get(sample_post.id) == sample_embedding


def test_delete_post_successfully_deletes_both_post_and_embedding(
    sample_post,
    mock_embedding_generator,
    unit_of_work,
    in_memory_post_storage,
    in_memory_embedding_storage,
) -> None:
    # Given a post and its post embeddings stored
    sample_embedding = mock_embedding_generator.generate(sample_post)
    with unit_of_work:
        in_memory_post_storage.save(sample_post)
        in_memory_embedding_storage.save(sample_embedding)

    assert in_memory_post_storage.get(sample_post.id) == sample_post
    assert in_memory_embedding_storage.get(sample_post.id) == sample_embedding

    # when deleting the post successfully
    service = PostStoreManagementService(
        embedding_generator=mock_embedding_generator,
        unit_of_work=unit_of_work,
        post_storage=in_memory_post_storage,
        embedding_storage=in_memory_embedding_storage,
    )
    service.delete_post(sample_post.id)

    # Then both post and post embedding are deleted. Atomic commit
    assert in_memory_post_storage.get(sample_post.id) is None
    assert in_memory_embedding_storage.get(sample_post.id) is None


def test_reembed_stale_posts_updates_only_missing_and_mismatched(
    post_factory,
    mock_embedding_generator,
    unit_of_work,
    in_memory_post_storage,
    in_memory_embedding_storage,
) -> None:
    p_current = post_factory(body="Current post")
    p_stale = post_factory(body="Stale post")
    p_missing = post_factory(body="Missing post")

    current_emb = mock_embedding_generator.generate(p_current)
    stale_emb = current_emb.model_copy(
        update={"post_id": p_stale.id, "embedding_model": "old-model"}
    )
    with unit_of_work:
        for post in (p_current, p_stale, p_missing):
            in_memory_post_storage.save(post)
        in_memory_embedding_storage.save(current_emb)
        in_memory_embedding_storage.save(stale_emb)

    service = PostStoreManagementService(
        embedding_generator=mock_embedding_generator,
        unit_of_work=unit_of_work,
        post_storage=in_memory_post_storage,
        embedding_storage=in_memory_embedding_storage,
    )

    updated = service.reembed_stale_posts(current_emb.embedding_model)
    assert updated == 2
    assert (
        in_memory_embedding_storage.get(p_stale.id).embedding_model
        == current_emb.embedding_model
    )
    assert (
        in_memory_embedding_storage.get(p_missing.id).embedding_model
        == current_emb.embedding_model
    )
    # Second call is a no-op
    assert service.reembed_stale_posts(current_emb.embedding_model) == 0
