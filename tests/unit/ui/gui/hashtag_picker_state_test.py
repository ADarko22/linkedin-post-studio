from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from linkedin_post_studio.domain.query import HashtagQuery
from linkedin_post_studio.ui.gui.hashtag_picker_state import (
    FetchApplyResult,
    HashtagFetchRequest,
    HashtagPickerState,
)


def test_dataclasses_are_frozen() -> None:
    request = HashtagFetchRequest(
        seq=1,
        page=1,
        append=False,
        query=HashtagQuery(hashtag_text=None, limit=20, page=1),
    )
    result = FetchApplyResult(applied=True, added_items=("python",))

    with pytest.raises(FrozenInstanceError):
        request.seq = 2  # type: ignore[misc]

    with pytest.raises(FrozenInstanceError):
        result.applied = False  # type: ignore[misc]


@pytest.mark.parametrize("invalid_page_size", [0, -1, -20])
def test_invalid_page_size_raises_value_error(invalid_page_size: int) -> None:
    with pytest.raises(ValueError):
        HashtagPickerState(page_size=invalid_page_size)


def test_initial_state_defaults() -> None:
    state = HashtagPickerState()
    assert state.search_text is None
    assert state.current_page == 1
    assert state.has_more is False
    assert state.loading is False
    assert state.fetched_once is False
    assert state.fetch_seq == 0
    assert state.loaded_items == ()


def test_start_initial_fetch_runs_once_and_skips_subsequent_calls() -> None:
    state = HashtagPickerState(page_size=15)

    first = state.start_initial_fetch()
    assert first == HashtagFetchRequest(
        seq=1,
        page=1,
        append=False,
        query=HashtagQuery(hashtag_text=None, limit=15, page=1),
    )
    assert state.loading is True
    assert state.fetched_once is False
    assert state.fetch_seq == 1

    # Skipped while loading
    assert state.start_initial_fetch() is None
    assert state.fetch_seq == 1

    # Marked fetched once applied; subsequent calls are skipped
    state.apply_fetch_result(seq=1, page=1, append=False, batch=["ai", "python"])
    assert state.fetched_once is True
    assert state.start_initial_fetch() is None
    assert state.fetch_seq == 1


def test_start_search_normalizes_whitespace_and_deduplicates() -> None:
    state = HashtagPickerState(page_size=2)
    initial = state.start_initial_fetch()
    assert initial is not None
    state.apply_fetch_result(seq=initial.seq, page=1, append=False, batch=["ai", "ml"])
    assert state.has_more is True

    # Normalized blank / None matches current search_text=None when fetched_once=True
    assert state.start_search(None) is None
    assert state.start_search("   ") is None
    assert state.fetch_seq == 1
    assert state.loaded_items == ("ai", "ml")

    # New search strips whitespace and resets pagination/items
    req = state.start_search("  py  ")
    assert req == HashtagFetchRequest(
        seq=2,
        page=1,
        append=False,
        query=HashtagQuery(hashtag_text="py", limit=2, page=1),
    )
    assert state.search_text == "py"
    assert state.loaded_items == ()
    assert state.current_page == 1
    assert state.has_more is False
    assert state.loading is True
    assert state.fetch_seq == 2

    # Same normalized search is skipped
    assert state.start_search("py") is None
    assert state.start_search("  py\t") is None
    assert state.fetch_seq == 2

    # Clearing search back to None triggers a fresh fetch
    cleared = state.start_search("   ")
    assert cleared == HashtagFetchRequest(
        seq=3,
        page=1,
        append=False,
        query=HashtagQuery(hashtag_text=None, limit=2, page=1),
    )
    assert state.search_text is None
    assert state.fetch_seq == 3


def test_start_search_before_initial_fetch_does_not_skip_none() -> None:
    state = HashtagPickerState(page_size=10)
    req = state.start_search("   ")
    assert req == HashtagFetchRequest(
        seq=1,
        page=1,
        append=False,
        query=HashtagQuery(hashtag_text=None, limit=10, page=1),
    )
    assert state.loading is True
    assert state.fetched_once is False


def test_start_next_page_guards_and_builds_append_request() -> None:
    state = HashtagPickerState(page_size=2)

    # Not allowed before any page indicates has_more=True
    assert state.start_next_page() is None

    req1 = state.start_initial_fetch()
    assert req1 is not None
    # Not allowed while loading
    assert state.start_next_page() is None

    state.apply_fetch_result(seq=req1.seq, page=1, append=False, batch=["ai", "ml"])
    assert state.has_more is True

    req2 = state.start_next_page()
    assert req2 == HashtagFetchRequest(
        seq=2,
        page=2,
        append=True,
        query=HashtagQuery(hashtag_text=None, limit=2, page=2),
    )
    assert state.loading is True
    assert state.fetch_seq == 2

    # Cannot request page 3 while page 2 is still loading
    assert state.start_next_page() is None


def test_apply_fetch_result_ignores_stale_idle_and_duplicate_responses() -> None:
    state = HashtagPickerState(page_size=2)

    # Reject seq=0 before any fetch has started
    idle = state.apply_fetch_result(seq=0, page=1, append=False, batch=["ai"])
    assert idle == FetchApplyResult(applied=False, added_items=())
    assert state.loaded_items == ()
    assert state.fetched_once is False

    # In-flight initial fetch superseded by search("py")
    req1 = state.start_initial_fetch()
    assert req1 is not None
    req2 = state.start_search("py")
    assert req2 is not None
    assert req2.seq == 2

    stale = state.apply_fetch_result(
        seq=req1.seq,
        page=1,
        append=False,
        batch=["stale_tag", "other_tag"],
    )
    assert stale == FetchApplyResult(applied=False, added_items=())
    assert state.loaded_items == ()
    assert state.current_page == 1
    assert state.has_more is False
    assert state.loading is True

    # Apply seq=2, then verify duplicate settlement for seq=2 is rejected
    applied = state.apply_fetch_result(
        seq=req2.seq,
        page=1,
        append=False,
        batch=["python", "pytest"],
    )
    assert applied == FetchApplyResult(applied=True, added_items=("python", "pytest"))
    duplicate = state.apply_fetch_result(
        seq=req2.seq,
        page=1,
        append=False,
        batch=["other"],
    )
    assert duplicate == FetchApplyResult(applied=False, added_items=())
    assert state.loaded_items == ("python", "pytest")


def test_apply_fetch_result_replace_append_dedup_and_empty_batches() -> None:
    state = HashtagPickerState(page_size=3)

    # Empty initial batch
    req_empty = state.start_initial_fetch()
    assert req_empty is not None
    res_empty = state.apply_fetch_result(
        seq=req_empty.seq,
        page=1,
        append=False,
        batch=[],
    )
    assert res_empty == FetchApplyResult(applied=True, added_items=())
    assert state.loaded_items == ()
    assert state.has_more is False
    assert state.fetched_once is True

    # Non-empty search -> full page 1 -> full page 2 with duplicates -> empty page 3
    req1 = state.start_search("a")
    assert req1 is not None
    res1 = state.apply_fetch_result(
        seq=req1.seq,
        page=1,
        append=False,
        batch=["ai", "ml", "python"],
    )
    assert res1 == FetchApplyResult(applied=True, added_items=("ai", "ml", "python"))
    assert state.loaded_items == ("ai", "ml", "python")
    assert state.current_page == 1
    assert state.has_more is True
    assert state.loading is False

    # Full page of all-duplicate items still reports has_more=True
    req2 = state.start_next_page()
    assert req2 is not None
    res2 = state.apply_fetch_result(
        seq=req2.seq,
        page=2,
        append=True,
        batch=["ai", "ml", "python"],
    )
    assert res2 == FetchApplyResult(applied=True, added_items=())
    assert state.loaded_items == ("ai", "ml", "python")
    assert state.current_page == 2
    assert state.has_more is True

    # Empty next page ends pagination without wiping loaded items
    req3 = state.start_next_page()
    assert req3 is not None
    res3 = state.apply_fetch_result(
        seq=req3.seq,
        page=3,
        append=True,
        batch=[],
    )
    assert res3 == FetchApplyResult(applied=True, added_items=())
    assert state.loaded_items == ("ai", "ml", "python")
    assert state.current_page == 3
    assert state.has_more is False
    assert state.loading is False


def test_fail_fetch_guards_and_allows_retry() -> None:
    state = HashtagPickerState(page_size=10)
    req1 = state.start_initial_fetch()
    assert req1 is not None

    # Failed initial fetch leaves fetched_once=False so reopening can retry
    state.fail_fetch(req1.seq)
    assert state.loading is False
    assert state.fetched_once is False
    # Late apply after fail_fetch is rejected
    assert state.apply_fetch_result(
        seq=req1.seq, page=1, append=False, batch=["ai"]
    ) == FetchApplyResult(applied=False, added_items=())

    retry_init = state.start_initial_fetch()
    assert retry_init is not None
    assert retry_init.seq == 2
    state.apply_fetch_result(seq=retry_init.seq, page=1, append=False, batch=["ai"])
    assert state.fetched_once is True

    # Failed search allows retrying the exact same query
    req_search = state.start_search("python")
    assert req_search is not None
    req_search_2 = state.start_search("rust")
    assert req_search_2 is not None

    # Stale failure does not clear active loading
    state.fail_fetch(req_search.seq)
    assert state.loading is True

    state.fail_fetch(req_search_2.seq)
    assert state.loading is False

    retry_search = state.start_search("rust")
    assert retry_search is not None
    assert retry_search.seq == 5


@pytest.mark.parametrize(
    ("selected_count", "expected"),
    [
        (-5, "Hashtags"),
        (-1, "Hashtags"),
        (0, "Hashtags"),
        (1, "Hashtags (1)"),
        (4, "Hashtags (4)"),
    ],
)
def test_format_trigger_label(selected_count: int, expected: str) -> None:
    assert HashtagPickerState.format_trigger_label(selected_count) == expected


def test_sync_page_size_resets_pagination_on_change_and_clears_search_on_db_reset() -> (
    None
):
    state = HashtagPickerState(page_size=2)
    req1 = state.start_search("ai")
    assert req1 is not None
    state.apply_fetch_result(
        seq=req1.seq, page=1, append=False, batch=["ai", "airflow"]
    )
    assert state.loaded_items == ("ai", "airflow")
    assert state.search_text == "ai"
    assert state.fetched_once is True
    assert state.has_more is True

    with pytest.raises(ValueError):
        state.sync_page_size(0)
    assert state.page_size == 2

    # Unchanged page size without reset is a no-op
    seq_before = state.fetch_seq
    assert state.sync_page_size(2) is False
    assert state.fetch_seq == seq_before
    assert state.loaded_items == ("ai", "airflow")
    assert state.search_text == "ai"
    assert state.fetched_once is True
    assert state.has_more is True

    # Page-size change resets cached pagination/in-flight state but keeps search_text
    req_in_flight = state.start_next_page()
    assert req_in_flight is not None
    assert state.loading is True
    assert state.sync_page_size(15) is True
    assert state.page_size == 15
    assert state.search_text == "ai"
    assert state.loaded_items == ()
    assert state.current_page == 1
    assert state.has_more is False
    assert state.fetched_once is False
    assert state.loading is False
    assert state.apply_fetch_result(
        seq=req_in_flight.seq, page=2, append=True, batch=["stale"]
    ) == FetchApplyResult(applied=False, added_items=())

    reloaded = state.start_initial_fetch()
    assert reloaded is not None
    assert reloaded.page == 1
    assert reloaded.append is False
    assert reloaded.query == HashtagQuery(hashtag_text="ai", limit=15, page=1)

    # DB reset clears search_text as well as pagination and in-flight state
    assert state.sync_page_size(15, reset=True) is True
    assert state.page_size == 15
    assert state.search_text is None
    assert state.loaded_items == ()
    assert state.current_page == 1
    assert state.has_more is False
    assert state.fetched_once is False
    assert state.loading is False
    assert state.apply_fetch_result(
        seq=reloaded.seq, page=1, append=False, batch=["stale"]
    ) == FetchApplyResult(applied=False, added_items=())

    fresh = state.start_initial_fetch()
    assert fresh is not None
    assert fresh.query == HashtagQuery(hashtag_text=None, limit=15, page=1)
