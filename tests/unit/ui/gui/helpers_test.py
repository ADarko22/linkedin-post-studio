from __future__ import annotations

import ast
import asyncio
import logging
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from linkedin_post_studio.app_context import AppContext
from linkedin_post_studio.config import (
    AppConfig,
    EmbeddingSettings,
    PersistenceSettings,
)
from linkedin_post_studio.domain.query import PostSortField, SortDirection
from linkedin_post_studio.ui.gui.helpers import (
    TaskTracker,
    apply_unicode_style_to_selection,
    build_notify_options,
    fetch_github_star_count,
    find_textarea_js,
    format_star_count,
    resolve_post_timestamp,
    run_blocking,
    toggle_post_sort,
    utf16_offset,
)


def test_helpers_module_does_not_import_nicegui() -> None:
    helpers_path = (
        Path(__file__).resolve().parents[4]
        / "src"
        / "linkedin_post_studio"
        / "ui"
        / "gui"
        / "helpers.py"
    )
    tree = ast.parse(helpers_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any(alias.name.startswith("nicegui") for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith("nicegui")


def test_apply_unicode_style_to_selection_toggles_and_updates_range() -> None:
    new_text, start, end = apply_unicode_style_to_selection(
        "Hello LinkedIn world", 6, 14, "bold"
    )
    assert new_text == "Hello 𝗟𝗶𝗻𝗸𝗲𝗱𝗜𝗻 world"
    assert (start, end) == (6, 14)

    toggled_back, start2, end2 = apply_unicode_style_to_selection(
        new_text, start, end, "bold"
    )
    assert toggled_back == "Hello LinkedIn world"
    assert (start2, end2) == (6, 14)

    unchanged, s0, e0 = apply_unicode_style_to_selection("Hello", 2, 2, "italic")
    assert unchanged == "Hello"
    assert (s0, e0) == (2, 2)


def test_utf16_offset_accounts_for_non_bmp_unicode() -> None:
    # "🚀 " has 1 emoji (2 UTF-16 code units) + 1 space (1 UTF-16 code unit) = 3 UTF-16 units
    text = "🚀 𝗛𝗲𝗹𝗹𝗼 world"
    assert utf16_offset(text, 2) == 3
    # "🚀 𝗛𝗲𝗹𝗹𝗼" has 1 emoji (2) + space (1) + 5 bold chars (10) = 13 UTF-16 units
    assert utf16_offset(text, 7) == 13

    js = find_textarea_js(42)
    assert "qRef" in js
    assert "c42" in js


def test_toggle_post_sort_switches_field_and_direction() -> None:
    by, direction = toggle_post_sort(
        PostSortField.CREATED_AT, SortDirection.DESC, PostSortField.CREATED_AT
    )
    assert (by, direction) == (PostSortField.CREATED_AT, SortDirection.ASC)

    by2, direction2 = toggle_post_sort(by, direction, PostSortField.WORD_COUNT)
    assert (by2, direction2) == (PostSortField.WORD_COUNT, SortDirection.DESC)


def test_run_blocking_tracks_context_busy_state_across_completion_and_error(
    tmp_path: Path,
) -> None:
    ctx = AppContext(
        config=AppConfig(
            storage=PersistenceSettings(db_path=tmp_path / "helpers.db"),
            embedding=EmbeddingSettings(local_model_path=tmp_path / "models" / "m"),
        ),
        offline=True,
    )
    main_thread = threading.current_thread()
    observed: list[tuple[bool, bool]] = []

    def ok_work() -> str:
        observed.append((ctx.is_busy, threading.current_thread() is not main_thread))
        return "ok"

    def failing_work() -> None:
        observed.append((ctx.is_busy, threading.current_thread() is not main_thread))
        raise RuntimeError("worker failed")

    async def exercise() -> str:
        assert await run_blocking(lambda: 42) == 42
        result = await run_blocking(ok_work, ctx=ctx)
        assert ctx.is_busy is False
        with pytest.raises(RuntimeError, match="worker failed"):
            await run_blocking(failing_work, ctx=ctx)
        assert ctx.is_busy is False
        return result

    try:
        assert asyncio.run(exercise()) == "ok"
        assert observed == [(True, True), (True, True)]
    finally:
        ctx.close()


def test_run_blocking_stays_busy_after_cancel_until_worker_finishes(
    tmp_path: Path,
) -> None:
    ctx = AppContext(
        config=AppConfig(
            storage=PersistenceSettings(db_path=tmp_path / "helpers_cancel.db"),
            embedding=EmbeddingSettings(local_model_path=tmp_path / "models" / "m"),
        ),
        offline=True,
    )
    release = threading.Event()

    async def exercise() -> None:
        loop = asyncio.get_running_loop()
        started = asyncio.Event()

        def blocking_work() -> str:
            loop.call_soon_threadsafe(started.set)
            assert release.wait(timeout=5.0)
            return "done"

        task = asyncio.create_task(run_blocking(blocking_work, ctx=ctx))
        try:
            await asyncio.wait_for(started.wait(), timeout=5.0)
            assert ctx.is_busy is True

            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

            assert ctx.is_busy is True
        finally:
            release.set()

        deadline = time.monotonic() + 5.0
        while ctx.is_busy and time.monotonic() < deadline:
            await asyncio.sleep(0.005)
        assert ctx.is_busy is False

    try:
        asyncio.run(exercise())
    finally:
        ctx.close()


def test_task_tracker_schedules_logs_failures_and_cancels(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tracker = TaskTracker()

    async def noop() -> None:
        return None

    # Outside a running event loop, schedule closes the coroutine cleanly and returns None.
    assert tracker.schedule(noop()) is None

    async def exercise() -> None:
        started = asyncio.Event()
        cancelled = False

        async def long_running() -> None:
            nonlocal cancelled
            started.set()
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                cancelled = True
                raise

        async def failing() -> None:
            raise RuntimeError("boom")

        with caplog.at_level(logging.ERROR):
            t_long = tracker.schedule(long_running())
            t_fail = tracker.schedule(failing())
            assert t_long is not None
            assert t_fail is not None

            await started.wait()
            await asyncio.gather(t_fail, return_exceptions=True)
            tracker.cancel_all()
            await asyncio.gather(t_long, return_exceptions=True)
            # Let done callbacks settle
            await asyncio.sleep(0)

        assert cancelled is True

    asyncio.run(exercise())
    error_records = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(error_records) == 1
    assert "Background UI task failed" in error_records[0].getMessage()
    assert error_records[0].exc_info is not None
    assert isinstance(error_records[0].exc_info[1], RuntimeError)


def test_build_notify_options_defaults_and_overrides() -> None:
    assert build_notify_options(type="positive") == {
        "position": "top-left",
        "close_button": "×",
        "timeout": 3500,
        "classes": "lips-toast",
        "type": "positive",
    }
    assert build_notify_options(type="negative")["timeout"] == 6000
    assert build_notify_options(type="warning")["timeout"] == 6000
    assert build_notify_options(type="ongoing")["timeout"] == 0
    assert "type" not in build_notify_options()

    custom = build_notify_options(
        type="warning",
        timeout=8000,
        close_button=False,
        classes="extra-cls",
        group=False,
    )
    assert custom == {
        "position": "top-left",
        "close_button": False,
        "timeout": 8000,
        "classes": "lips-toast extra-cls",
        "type": "warning",
        "group": False,
    }


def test_format_star_count() -> None:
    assert format_star_count(0) == "0"
    assert format_star_count(42) == "42"
    assert format_star_count(999) == "999"
    assert format_star_count(1000) == "1k"
    assert format_star_count(1250) == "1.2k"
    assert format_star_count(12_300) == "12.3k"


def test_fetch_github_star_count_caches_and_fails_silently(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from io import BytesIO

    from linkedin_post_studio.ui.gui import helpers as helpers_mod

    helpers_mod._STAR_COUNT_CACHE.clear()
    calls = 0

    class _FakeResp(BytesIO):
        def __enter__(self) -> _FakeResp:
            return self

        def __exit__(self, *_args: object) -> None:
            self.close()

    def _fake_urlopen(_req: object, timeout: float = 3.0) -> _FakeResp:
        nonlocal calls
        calls += 1
        return _FakeResp(b'{"stargazers_count": 37}')

    monkeypatch.setattr(helpers_mod.urllib.request, "urlopen", _fake_urlopen)
    assert fetch_github_star_count("owner/repo-ok") == 37
    # Second call within TTL must hit the in-memory cache without another HTTP call.
    assert fetch_github_star_count("owner/repo-ok") == 37
    assert calls == 1

    def _fail_urlopen(_req: object, timeout: float = 3.0) -> _FakeResp:
        raise OSError("offline")

    monkeypatch.setattr(helpers_mod.urllib.request, "urlopen", _fail_urlopen)
    assert fetch_github_star_count("owner/repo-offline") is None


def test_resolve_post_timestamp_preserves_today_time_and_handles_backdated() -> None:
    fixed_now = datetime(2026, 12, 20, 14, 30, 0, tzinfo=UTC)
    assert resolve_post_timestamp("2026-12-20", now=fixed_now) == fixed_now
    assert resolve_post_timestamp("", now=fixed_now) == fixed_now
    assert resolve_post_timestamp("not-a-date", now=fixed_now) == fixed_now
    assert resolve_post_timestamp("2026-06-15", now=fixed_now) == datetime(
        2026, 6, 15, 0, 0, 0, tzinfo=UTC
    )
