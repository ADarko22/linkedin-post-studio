from __future__ import annotations

from linkedin_post_studio.config import AppConfig
from linkedin_post_studio.domain.post import Post
from linkedin_post_studio.domain.query import (
    MatchMode,
    MultiValueFilter,
    PostSortField,
    SortDirection,
)
from linkedin_post_studio.domain.storage import PostGetQuery
from linkedin_post_studio.ui.gui.helpers import (
    PageCursor,
    PostFilterValues,
    toggle_post_sort,
)

DEFAULT_PAGE_SIZE = 20
MIN_PAGE_SIZE = 1
MAX_PAGE_SIZE = 200


class PostsState:
    def __init__(
        self,
        *,
        limit: int = DEFAULT_PAGE_SIZE,
        page: int = 1,
        search_term: str = "",
        filters: PostFilterValues | None = None,
        hashtags: MultiValueFilter[str] | None = None,
        sort_by: PostSortField = PostSortField.CREATED_AT,
        sort_direction: SortDirection = SortDirection.DESC,
    ) -> None:
        self._pagination = PageCursor(limit=limit, page=page)
        self.search_term = search_term
        self.filters = filters if filters is not None else PostFilterValues()
        self.hashtags: MultiValueFilter[str] = (
            hashtags if hashtags is not None else MultiValueFilter[str]()
        )
        self.sort_by = sort_by
        self.sort_direction = sort_direction

    @property
    def limit(self) -> int:
        return self._pagination.limit

    @limit.setter
    def limit(self, value: int) -> None:
        self._pagination.limit = value

    @property
    def page(self) -> int:
        return self._pagination.page

    @page.setter
    def page(self, value: int) -> None:
        self._pagination.page = value

    def set_limit(self, raw_limit: int | float | None) -> int:
        self._pagination.limit = max(MIN_PAGE_SIZE, int(raw_limit or DEFAULT_PAGE_SIZE))
        return self._pagination.limit

    def sync_config(self, cfg: AppConfig, *, db_changed: bool = False) -> bool:
        """Apply updated storage config; return True when posts should be reloaded."""
        new_limit = max(MIN_PAGE_SIZE, int(cfg.storage.post_get_all_page_size))
        limit_changed = new_limit != self.limit
        if not limit_changed and not db_changed:
            return False
        self.limit = new_limit
        if db_changed:
            self.clear_hashtags()
        self.reset_page()
        return True

    def reset_page(self) -> None:
        self._pagination.reset()

    def can_go_prev(self) -> bool:
        return self._pagination.can_go_prev()

    def can_go_next(self, current_result_count: int) -> bool:
        return self._pagination.can_go_next(current_result_count)

    def prev_page(self) -> bool:
        return self._pagination.prev()

    def next_page(self) -> None:
        self._pagination.next()

    def toggle_sort(self, field_name: PostSortField) -> None:
        self.sort_by, self.sort_direction = toggle_post_sort(
            self.sort_by, self.sort_direction, field_name
        )
        self.reset_page()

    def set_hashtag_selected(self, hashtag: str, selected: bool) -> None:
        current = list(self.hashtags.values)
        if selected and hashtag not in current:
            current.append(hashtag)
        elif not selected and hashtag in current:
            current.remove(hashtag)
        self.hashtags = MultiValueFilter(
            values=current,
            match_mode=self.hashtags.match_mode,
        )
        self.reset_page()

    def set_hashtag_match_mode(self, match_mode: MatchMode) -> None:
        if self.hashtags.match_mode == match_mode:
            return
        self.hashtags = MultiValueFilter(
            values=list(self.hashtags.values),
            match_mode=match_mode,
        )
        self.reset_page()

    def clear_hashtags(self) -> None:
        if not self.hashtags.values:
            return
        self.hashtags = MultiValueFilter[str](
            values=[],
            match_mode=self.hashtags.match_mode,
        )
        self.reset_page()

    def build_query(self) -> PostGetQuery:
        created_from, created_to = self.filters.to_date_bounds()
        return PostGetQuery(
            origins=list(self.filters.origins),
            statuses=list(self.filters.statuses),
            hashtags=self.hashtags,
            created_from=created_from,
            created_to=created_to,
            sort_by=self.sort_by,
            sort_direction=self.sort_direction,
            limit=self.limit,
            page=self.page,
        )

    def filter_posts(self, posts: list[Post]) -> list[Post]:
        needle = self.search_term.strip().lower()
        if not needle:
            return posts
        return [
            p
            for p in posts
            if needle in p.body.lower()
            or any(needle in tag.lower() for tag in p.hashtags)
        ]
