from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from linkedin_post_studio.domain.query import HashtagQuery


@dataclass(frozen=True)
class HashtagFetchRequest:
    """Immutable request parameters for fetching a page of hashtags."""

    seq: int
    page: int
    append: bool
    query: HashtagQuery


@dataclass(frozen=True)
class FetchApplyResult:
    """Result of attempting to apply a hashtag fetch response."""

    applied: bool
    added_items: tuple[str, ...]


@dataclass
class HashtagPickerState:
    """Pure state machine for paginated, searchable hashtag selection."""

    page_size: int = 20
    search_text: str | None = None
    current_page: int = 1
    has_more: bool = False
    loading: bool = False
    fetched_once: bool = False
    fetch_seq: int = 0
    _loaded_items: list[str] = field(default_factory=list, init=False, repr=False)
    _last_failed: bool = field(default=False, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.page_size <= 0:
            raise ValueError("page_size must be greater than 0")

    @property
    def loaded_items(self) -> tuple[str, ...]:
        """Return loaded hashtags as an immutable tuple."""
        return tuple(self._loaded_items)

    def start_initial_fetch(self) -> HashtagFetchRequest | None:
        """Start the initial page-1 fetch once; skip while loading or after success."""
        if self.fetched_once or self.loading:
            return None
        return self._begin_fetch(page=1, append=False)

    def start_search(self, raw: str | None) -> HashtagFetchRequest | None:
        """Normalize search text and start a fresh page-1 fetch if it changed."""
        normalized = raw.strip() if raw is not None else None
        if not normalized:
            normalized = None
        # Allow searches before the first successful fetch or after a failure so
        # transient errors remain retryable.
        if (
            self.fetched_once
            and not self._last_failed
            and normalized == self.search_text
        ):
            return None

        self.search_text = normalized
        self._loaded_items = []
        self.current_page = 1
        self.has_more = False
        return self._begin_fetch(page=1, append=False)

    def start_next_page(self) -> HashtagFetchRequest | None:
        """Start fetching the next page when more results exist and idle."""
        if self.loading or not self.has_more:
            return None
        return self._begin_fetch(page=self.current_page + 1, append=True)

    def apply_fetch_result(
        self,
        seq: int,
        *,
        page: int,
        append: bool,
        batch: Sequence[str],
    ) -> FetchApplyResult:
        """Apply a fetch response if it matches the active in-flight request."""
        # Reject idle, duplicate, or superseded responses so only the active
        # request can mutate state.
        if not self.loading or seq != self.fetch_seq:
            return FetchApplyResult(applied=False, added_items=())

        self.loading = False
        self.fetched_once = True
        self._last_failed = False
        self.current_page = page
        # Pagination depends on the raw backend batch size rather than deduplicated
        # count so duplicate boundary items do not prematurely hide later pages.
        self.has_more = len(batch) >= self.page_size

        if not append:
            self._loaded_items = []

        # Preserve display order while preventing duplicates across overlapping pages.
        seen = set(self._loaded_items)
        added: list[str] = []
        for item in batch:
            if item in seen:
                continue
            seen.add(item)
            self._loaded_items.append(item)
            added.append(item)

        return FetchApplyResult(applied=True, added_items=tuple(added))

    def fail_fetch(self, seq: int) -> None:
        """Clear loading state only if the failed request is still active."""
        # Ignore failures from superseded or already-settled requests.
        if not self.loading or seq != self.fetch_seq:
            return
        self.loading = False
        self._last_failed = True

    def sync_page_size(self, page_size: int, *, reset: bool = False) -> bool:
        """Update page size and reset cached pagination when size changes or DB resets."""
        if page_size <= 0:
            raise ValueError("page_size must be greater than 0")
        changed = page_size != self.page_size
        self.page_size = page_size
        if not reset and not changed:
            return False
        if reset:
            self.search_text = None
        # Advance fetch_seq so any in-flight response from the previous query/DB is ignored.
        self.fetch_seq += 1
        self._loaded_items = []
        self.current_page = 1
        self.has_more = False
        self.fetched_once = False
        self.loading = False
        self._last_failed = False
        return True

    @staticmethod
    def format_trigger_label(selected_count: int) -> str:
        """Format the picker trigger button label with optional selection count."""
        if selected_count <= 0:
            return "Hashtags"
        return f"Hashtags ({selected_count})"

    def _begin_fetch(self, *, page: int, append: bool) -> HashtagFetchRequest:
        # Monotonic sequence id allows async callers to detect and ignore stale
        # responses after a newer search or fetch starts.
        self.fetch_seq += 1
        self.loading = True
        self._last_failed = False
        return HashtagFetchRequest(
            seq=self.fetch_seq,
            page=page,
            append=append,
            query=HashtagQuery(
                hashtag_text=self.search_text,
                limit=self.page_size,
                page=page,
            ),
        )
