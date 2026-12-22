from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from linkedin_post_studio.config import AppConfig, PersistenceSettings
from linkedin_post_studio.domain.post import Post, PostOrigin, PostStatus
from linkedin_post_studio.domain.query import MatchMode, PostSortField, SortDirection
from linkedin_post_studio.ui.gui.helpers import PageCursor, PostFilterValues
from linkedin_post_studio.ui.gui.posts_state import DEFAULT_PAGE_SIZE, PostsState


def _make_post(
    idx: int,
    *,
    body: str = "Post body",
    hashtags: set[str] | None = None,
    origin: PostOrigin = PostOrigin.HUMAN,
    status: PostStatus = PostStatus.PUBLISHED,
) -> Post:
    return Post(
        id=UUID(int=idx),
        url=None,
        body=body,
        hashtags=hashtags if hashtags is not None else set(),
        origin=origin,
        status=status,
        created_at=datetime(2026, 3, 15, 14, 30, tzinfo=UTC),
        updated_at=datetime(2026, 3, 15, 14, 30, tzinfo=UTC),
    )


def test_posts_state_pagination_and_query() -> None:
    state = PostsState(
        limit=10,
        filters=PostFilterValues(
            origins=[PostOrigin.HUMAN],
            statuses=[PostStatus.PUBLISHED],
            date_from="2026-03-01",
            date_to="2026-03-31",
        ),
    )
    assert state.pagination.can_go_prev() is False
    assert state.pagination.prev() is False
    assert state.pagination.can_go_next(10) is True
    assert state.pagination.can_go_next(9) is False

    state.pagination.next()
    assert state.pagination.page == 2
    assert state.pagination.can_go_prev() is True

    query = state.build_query()
    assert query.page == 2
    assert query.limit == 10
    assert query.origins == [PostOrigin.HUMAN]
    assert query.statuses == [PostStatus.PUBLISHED]
    assert query.created_from == datetime(2026, 3, 1, tzinfo=UTC)
    assert query.created_to == datetime(2026, 3, 31, 23, 59, 59, 999999, tzinfo=UTC)

    state.pagination.reset()
    assert state.pagination.page == 1


def test_posts_state_filter_posts_matches_body_and_hashtags() -> None:
    p1 = _make_post(1, body="Clean architecture in Python", hashtags={"python"})
    p2 = _make_post(2, body="Leadership notes", hashtags={"management"})

    state = PostsState(search_term="python")
    assert state.filter_posts([p1, p2]) == [p1]

    state.search_term = "manage"
    assert state.filter_posts([p1, p2]) == [p2]

    state.search_term = ""
    assert state.filter_posts([p1, p2]) == [p1, p2]


def test_posts_state_toggle_sort_resets_page_and_updates_query() -> None:
    state = PostsState(page=3)
    assert state.sort_by == PostSortField.CREATED_AT
    assert state.sort_direction == SortDirection.DESC

    state.toggle_sort(PostSortField.CREATED_AT)
    assert state.pagination.page == 1
    assert state.sort_direction == SortDirection.ASC

    state.pagination.next()
    state.toggle_sort(PostSortField.WORD_COUNT)
    assert state.pagination.page == 1
    assert state.sort_by == PostSortField.WORD_COUNT
    assert state.sort_direction == SortDirection.DESC

    query = state.build_query()
    assert query.sort_by == PostSortField.WORD_COUNT
    assert query.sort_direction == SortDirection.DESC


def test_posts_state_hashtag_selection_mode_and_clear() -> None:
    state = PostsState(page=3)

    state.set_hashtag_selected("python", True)
    state.set_hashtag_selected("python", True)
    state.set_hashtag_selected("ai", True)
    assert state.hashtags.values == ["python", "ai"]
    assert state.pagination.page == 1

    state.pagination.next()
    state.set_hashtag_match_mode(MatchMode.AND)
    assert state.hashtags.match_mode == MatchMode.AND
    assert state.pagination.page == 1

    # No-op mode change preserves page
    state.pagination.next()
    state.set_hashtag_match_mode(MatchMode.AND)
    assert state.pagination.page == 2

    state.set_hashtag_selected("python", False)
    assert state.hashtags.values == ["ai"]
    assert state.pagination.page == 1

    state.pagination.next()
    state.clear_hashtags()
    assert state.hashtags.values == []
    assert state.hashtags.match_mode == MatchMode.AND
    assert state.pagination.page == 1
    assert state.build_query().hashtags == state.hashtags

    # Clearing when already empty is a no-op on page
    state.pagination.next()
    state.clear_hashtags()
    assert state.pagination.page == 2


def test_posts_state_set_limit_defaults_and_clamps() -> None:
    state = PostsState()
    assert state.set_limit(None) == DEFAULT_PAGE_SIZE
    assert state.set_limit(0) == DEFAULT_PAGE_SIZE
    assert state.set_limit(-5) == 1
    assert state.set_limit(35.0) == 35


def test_page_cursor_and_filter_date_bounds() -> None:
    cursor = PageCursor(limit=5, page=2)
    assert cursor.can_go_prev() is True
    assert cursor.prev() is True
    assert cursor.page == 1
    assert cursor.prev() is False
    cursor.next()
    assert cursor.page == 2
    assert cursor.can_go_next(5) is True
    assert cursor.can_go_next(4) is False
    cursor.reset()
    assert cursor.page == 1

    filters = PostFilterValues(date_from="2026-03-01", date_to="invalid")
    start, end = filters.to_date_bounds()
    assert start == datetime(2026, 3, 1, tzinfo=UTC)
    assert end is None


def test_posts_state_sync_config_handles_page_size_and_db_change() -> None:
    state = PostsState(limit=10, page=3)
    state.set_hashtag_selected("python", True)
    state.pagination.next()
    assert state.pagination.page == 2

    same_cfg = AppConfig(storage=PersistenceSettings(post_get_all_page_size=10))
    assert state.sync_config(same_cfg) is False
    assert state.pagination.limit == 10
    assert state.pagination.page == 2
    assert state.hashtags.values == ["python"]

    resized_cfg = AppConfig(storage=PersistenceSettings(post_get_all_page_size=25))
    assert state.sync_config(resized_cfg) is True
    assert state.pagination.limit == 25
    assert state.pagination.page == 1
    assert state.hashtags.values == ["python"]

    state.pagination.next()
    assert state.pagination.page == 2
    assert state.sync_config(resized_cfg, db_changed=True) is True
    assert state.pagination.limit == 25
    assert state.pagination.page == 1
    assert state.hashtags.values == []
