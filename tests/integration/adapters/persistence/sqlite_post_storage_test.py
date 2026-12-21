from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest

from linkedin_post_studio.adapters.persistence.database import create_sqlite_connection
from linkedin_post_studio.adapters.persistence.sqlite_post_storage import (
    SqlitePostStorage,
)
from linkedin_post_studio.config import PersistenceSettings
from linkedin_post_studio.domain.post import Post, PostOrigin, PostStatus
from linkedin_post_studio.domain.query import HashtagQuery, MatchMode, MultiValueFilter
from linkedin_post_studio.domain.storage import PostGetQuery


def test_get_unknown_post_id_returns_none(in_memory_post_storage, sample_post) -> None:
    no_post = in_memory_post_storage.get(UUID(int=0))
    assert no_post is None


def test_save_then_get_returns_an_equal_post(
    in_memory_post_storage, sample_post
) -> None:
    in_memory_post_storage.save(sample_post)
    post = in_memory_post_storage.get(sample_post.id)
    assert post == sample_post


def test_save_then_delete_removes_existing_post(
    in_memory_post_storage, sample_post
) -> None:
    in_memory_post_storage.save(sample_post)
    post = in_memory_post_storage.get(sample_post.id)
    assert post == sample_post
    in_memory_post_storage.delete(sample_post.id)
    assert in_memory_post_storage.get(sample_post.id) is None


def test_save_same_id_twice_updates_the_post(
    in_memory_post_storage, sample_post
) -> None:
    in_memory_post_storage.save(sample_post)
    updated_post = sample_post.model_copy(update={"body": "Updated Body"})
    in_memory_post_storage.save(updated_post)
    post = in_memory_post_storage.get(sample_post.id)
    assert post == updated_post


def test_uncommitted_save_is_not_visible_from_second_connection(
    tmp_path: Path, sample_post: Post
) -> None:
    db_path = tmp_path / "test.db"
    settings = PersistenceSettings(db_path=db_path)

    conn1 = create_sqlite_connection(settings)
    conn2 = create_sqlite_connection(settings)

    storage1 = SqlitePostStorage(conn1)
    storage1.save(sample_post)
    assert storage1.get(sample_post.id) == sample_post

    # changes from storage1 connection are not visible to storage2 because save is not committed!
    storage2 = SqlitePostStorage(conn2)
    assert storage2.get(sample_post.id) is None


def test_uncommitted_delete_is_not_visible_from_second_connection(
    tmp_path: Path, sample_post: Post
) -> None:
    db_path = tmp_path / "test.db"
    settings = PersistenceSettings(db_path=db_path)

    conn1 = create_sqlite_connection(settings)
    storage1 = SqlitePostStorage(conn1)

    conn2 = create_sqlite_connection(settings)
    storage2 = SqlitePostStorage(conn2)

    storage1.save(sample_post)
    conn1.commit()
    assert storage2.get(sample_post.id) == sample_post

    storage1.delete(sample_post.id)
    assert storage1.get(sample_post.id) is None

    # changes from storage1 connection are not visible to storage2 because delete is not committed!
    assert storage2.get(sample_post.id) == sample_post


def test_save_get_all_posts_raises_error_on_invalid_pagination(
    post_factory, in_memory_post_storage
):
    posts_count = 12
    # all posts with same created_at
    posts = [post_factory() for _ in range(posts_count)]

    for post in posts:
        in_memory_post_storage.save(post)

    with pytest.raises(ValueError):
        in_memory_post_storage.get_all(PostGetQuery(limit=0))

    with pytest.raises(ValueError):
        in_memory_post_storage.get_all(PostGetQuery(page=0))


def test_save_and_get_all_posts_with_pagination(
    post_factory, in_memory_post_storage
) -> None:
    posts_count = 12
    base_date = datetime.fromisoformat("2023-01-01T00:00:00Z")
    posts = [
        post_factory(created_at=base_date + timedelta(minutes=i))
        for i in range(posts_count)
    ]

    for post in posts:
        in_memory_post_storage.save(post)

    expected_ids = [
        p.id for p in sorted(posts, key=lambda p: p.created_at, reverse=True)
    ]
    page_size = posts_count // 2

    # first half posts are retrieved and is sorted by created_at
    page_1 = in_memory_post_storage.get_all(PostGetQuery(limit=page_size, page=1))
    assert [p.id for p in page_1] == expected_ids[:page_size]

    # second half posts are retrieved and is sorted by created_at
    page_2 = in_memory_post_storage.get_all(PostGetQuery(limit=page_size, page=2))
    assert [p.id for p in page_2] == expected_ids[page_size:]


def test_save_and_get_all_posts_with_pagination_tiebreak_on_ids(
    post_factory, in_memory_post_storage
) -> None:
    posts_count = 12
    # all posts with same created_at
    posts = [post_factory() for _ in range(posts_count)]

    for post in posts:
        in_memory_post_storage.save(post)

    expected_ids = [p.id for p in sorted(posts, key=lambda p: p.id, reverse=True)]

    # all posts are sorted by id desc
    all_posts = in_memory_post_storage.get_all(PostGetQuery(limit=posts_count, page=1))
    assert [p.id for p in all_posts] == expected_ids


def test_save_and_get_all_posts_with_draft_status(
    post_factory, in_memory_post_storage
) -> None:
    posts_count = 12
    statuses = [PostStatus.DRAFT, PostStatus.PUBLISHED]
    posts = [
        post_factory(status=statuses[i % len(statuses)]) for i in range(posts_count)
    ]

    for post in posts:
        in_memory_post_storage.save(post)

    # retrieve all posts with PostStatus.DRAFT
    query = PostGetQuery(limit=len(posts), page=1, statuses=[PostStatus.DRAFT])
    all_posts = in_memory_post_storage.get_all(query)

    expected_ids = {p.id for p in posts if p.status == PostStatus.DRAFT}
    assert {p.id for p in all_posts} == expected_ids


def test_save_and_get_all_posts_with_ai_origin(
    post_factory, in_memory_post_storage
) -> None:
    posts_count = 12
    origins = [PostOrigin.HUMAN, PostOrigin.AI_DRAFT, PostOrigin.AI_EDIT]
    posts = [post_factory(origin=origins[i % len(origins)]) for i in range(posts_count)]

    for post in posts:
        in_memory_post_storage.save(post)

    # retrieve all posts with PostOrigin.AI_DRAFT or PostOrigin.AI_EDIT
    query = PostGetQuery(
        limit=len(posts), page=1, origins=[PostOrigin.AI_DRAFT, PostOrigin.AI_EDIT]
    )
    all_posts = in_memory_post_storage.get_all(query)

    expected_ids = {
        p.id
        for p in posts
        if p.origin == PostOrigin.AI_DRAFT or p.origin == PostOrigin.AI_EDIT
    }
    assert {p.id for p in all_posts} == expected_ids


def test_word_count_is_persisted_and_backfilled_for_legacy_rows(
    tmp_path: Path, sample_post: Post
) -> None:
    import json

    db_path = tmp_path / "word_count.db"
    conn = create_sqlite_connection(PersistenceSettings(db_path=db_path))
    storage = SqlitePostStorage(conn)

    storage.save(sample_post)
    loaded = storage.get(sample_post.id)
    assert loaded is not None
    assert loaded.word_count == len(sample_post.body.split())

    raw_doc = json.loads(
        conn.execute(
            "SELECT doc FROM posts WHERE id = ?", (str(sample_post.id),)
        ).fetchone()["doc"]
    )
    assert raw_doc["word_count"] == loaded.word_count

    # Simulate a legacy row stored without word_count
    raw_doc.pop("word_count")
    conn.execute(
        "UPDATE posts SET doc = ? WHERE id = ?",
        (json.dumps(raw_doc), str(sample_post.id)),
    )
    legacy_loaded = storage.get(sample_post.id)
    assert legacy_loaded is not None
    assert legacy_loaded.word_count == len(sample_post.body.split())
    conn.close()


def test_post_hashtags_index_triggers_and_cluster_queries(post_factory, tmp_path: Path):
    from linkedin_post_studio.domain.insights import ClusterQuery
    from linkedin_post_studio.domain.query import (
        ClusterSortField,
        PostSortField,
        SortDirection,
    )

    db_path = tmp_path / "hashtags.db"
    conn = create_sqlite_connection(PersistenceSettings(db_path=db_path))
    storage = SqlitePostStorage(conn)

    now = datetime.now(UTC)
    p1 = post_factory(
        body="First #ai #python",
        hashtags={"ai", "python"},
        origin=PostOrigin.HUMAN,
        status=PostStatus.PUBLISHED,
        created_at=now - timedelta(days=2),
        updated_at=now - timedelta(days=2),
    )

    p2 = post_factory(
        body="Second post #ai #ml",
        hashtags={"ai", "ml"},
        origin=PostOrigin.HUMAN,
        status=PostStatus.PUBLISHED,
        created_at=now - timedelta(days=1),
        updated_at=now - timedelta(days=1),
    )

    p3 = post_factory(
        body="Third post with extra words here #python",
        hashtags={"python"},
        origin=PostOrigin.AI_DRAFT,
        status=PostStatus.DRAFT,
        created_at=now,
        updated_at=now,
    )

    for post in (p1, p2, p3):
        storage.save(post)
    conn.commit()

    # Hashtags retrieval
    query = HashtagQuery(hashtag_text="ai")
    ai_hashtag = storage.get_hashtags(query)
    assert ai_hashtag == ["ai"]

    query = HashtagQuery(hashtag_text="py")
    python_hashtag = storage.get_hashtags(query)
    assert python_hashtag == ["python"]

    # Clusters sorted by count DESC
    clusters_desc = storage.get_clusters(
        ClusterQuery(sort_by=ClusterSortField.COUNT, sort_direction=SortDirection.DESC)
    )
    assert [(c.key, c.count) for c in clusters_desc] == [
        ("ai", 2),
        ("python", 2),
        ("ml", 1),
    ]

    # Clusters sorted by count ASC with pagination
    clusters_asc = storage.get_clusters(
        ClusterQuery(
            sort_by=ClusterSortField.COUNT,
            sort_direction=SortDirection.ASC,
            limit=2,
            page=1,
        )
    )
    assert [(c.key, c.count) for c in clusters_asc] == [("ml", 1), ("ai", 2)]

    # Multi-hashtag OR vs AND filtering on posts
    or_posts = storage.get_all(
        PostGetQuery(
            hashtags=MultiValueFilter(values=["ai", "python"], match_mode=MatchMode.OR)
        )
    )
    assert {p.id for p in or_posts} == {p1.id, p2.id, p3.id}

    and_posts = storage.get_all(
        PostGetQuery(
            hashtags=MultiValueFilter(values=["ai", "python"], match_mode=MatchMode.AND)
        )
    )
    assert [p.id for p in and_posts] == [p1.id]

    # Sort by word_count ASC
    sorted_by_words = storage.get_all(
        PostGetQuery(sort_by=PostSortField.WORD_COUNT, sort_direction=SortDirection.ASC)
    )
    assert [p.id for p in sorted_by_words] == [p1.id, p2.id, p3.id]

    # Update trigger updates post_hashtags
    updated_p3 = p3.model_copy(update={"hashtags": {"rust"}})
    storage.save(updated_p3)
    conn.commit()
    clusters_after_update = storage.get_clusters(ClusterQuery())
    assert ("rust", 1) in [(c.key, c.count) for c in clusters_after_update]
    assert ("python", 1) in [(c.key, c.count) for c in clusters_after_update]

    # Delete trigger removes post_hashtags
    storage.delete(p1.id)
    conn.commit()
    clusters_after_delete = storage.get_clusters(ClusterQuery())
    assert {c.key: c.count for c in clusters_after_delete} == {
        "ai": 1,
        "ml": 1,
        "rust": 1,
    }

    # Filter clusters by origin, status, and date range
    filtered_clusters = storage.get_clusters(
        ClusterQuery(
            origins=[PostOrigin.HUMAN],
            statuses=[PostStatus.PUBLISHED],
            created_from=p2.created_at,
            created_to=p2.created_at,
        )
    )
    assert [(c.key, c.count) for c in filtered_clusters] == [
        ("ai", 1),
        ("ml", 1),
    ]

    # Hash-only strings are ignored by triggers
    hash_only_post = post_factory(
        body="Hash edge case #clean",
        hashtags={"#", "  ##  ", "#clean"},
        origin=PostOrigin.HUMAN,
        status=PostStatus.PUBLISHED,
        created_at=datetime(2026, 2, 1, tzinfo=UTC),
        updated_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    storage.save(hash_only_post)
    conn.commit()
    rows = conn.execute(
        "SELECT hashtag FROM post_hashtags WHERE post_id = ?",
        (str(hash_only_post.id),),
    ).fetchall()
    assert [r["hashtag"] for r in rows] == ["clean"]
    conn.close()


def test_get_all_posts_filters_by_post_ids_with_pagination(
    post_factory, in_memory_post_storage
) -> None:
    base_date = datetime(2026, 3, 1, tzinfo=UTC)
    posts = [
        post_factory(
            created_at=base_date + timedelta(days=i),
            updated_at=base_date + timedelta(days=i),
        )
        for i in range(4)
    ]
    for post in posts:
        in_memory_post_storage.save(post)

    target_ids = [posts[0].id, posts[2].id, posts[3].id]
    page_1 = in_memory_post_storage.get_all(
        PostGetQuery(post_ids=target_ids, limit=2, page=1)
    )
    page_2 = in_memory_post_storage.get_all(
        PostGetQuery(post_ids=target_ids, limit=2, page=2)
    )

    assert [p.id for p in page_1] == [posts[3].id, posts[2].id]
    assert [p.id for p in page_2] == [posts[0].id]
