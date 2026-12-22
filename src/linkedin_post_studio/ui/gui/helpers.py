from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.request
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from linkedin_post_studio.domain.post import Post, PostOrigin, PostStatus
from linkedin_post_studio.domain.post_helpers import (
    toggle_unicode_style,
)
from linkedin_post_studio.domain.query import PostSortField, SortDirection

if TYPE_CHECKING:
    from linkedin_post_studio.app_context import AppContext

logger = logging.getLogger(__name__)


class TaskTracker:
    """Track fire-and-forget asyncio tasks, logging failures and cancelling on cleanup."""

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()

    def schedule(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task[Any] | None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            return None
        task = loop.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._on_done)
        return task

    def cancel_all(self) -> None:
        for task in self._tasks:
            task.cancel()

    def _on_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.exception("Background UI task failed", exc_info=exc)


async def run_blocking[T](fn: Callable[[], T], *, ctx: AppContext | None = None) -> T:
    """Run synchronous I/O, embedding, or CrewAI calls off the event loop."""
    if ctx is None:
        return await asyncio.to_thread(fn)

    def _tracked() -> T:
        with ctx.track_task():
            return fn()

    # Track on both sides so cancelling the coroutine cannot mark ctx idle while the worker still runs.
    with ctx.track_task():
        return await asyncio.to_thread(_tracked)


async def run_cancellable_blocking[T](
    fn: Callable[[], T],
    *,
    ctx: AppContext,
    stop_signal: asyncio.Event,
) -> tuple[T | None, bool]:
    """Run fn off the event loop, returning (None, True) early if stop_signal is set."""
    worker_task = asyncio.create_task(run_blocking(fn, ctx=ctx))
    stop_task = asyncio.create_task(stop_signal.wait())
    done, _ = await asyncio.wait(
        {worker_task, stop_task},
        return_when=asyncio.FIRST_COMPLETED,
    )
    if stop_task in done and worker_task not in done:
        # Quietly consume any late exception once the background thread finishes.
        worker_task.add_done_callback(
            lambda t: t.exception() if not t.cancelled() else None
        )
        return None, True
    stop_task.cancel()
    return worker_task.result(), False


def apply_unicode_style_to_selection(
    text: str,
    start: int,
    end: int,
    style: Literal["bold", "italic"],
) -> tuple[str, int, int]:
    """Toggle Unicode bold/italic on [start:end] and return (new_text, new_start, new_end)."""
    length = len(text)
    clamped_start = max(0, min(start, length))
    clamped_end = max(0, min(end, length))
    if clamped_start >= clamped_end:
        return text, clamped_start, clamped_end
    transformed = toggle_unicode_style(text[clamped_start:clamped_end], style)
    new_text = f"{text[:clamped_start]}{transformed}{text[clamped_end:]}"
    return new_text, clamped_start, clamped_start + len(transformed)


def parse_filter_date(raw: str | None, *, end_of_day: bool = False) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None
    if end_of_day:
        return parsed.replace(
            hour=23, minute=59, second=59, microsecond=999999, tzinfo=UTC
        )
    return parsed.replace(tzinfo=UTC)


def resolve_post_timestamp(
    raw_date: str | None, *, now: datetime | None = None
) -> datetime:
    """Resolve an Add Post date-picker value to a UTC timestamp.

    Preserves the exact current time when today's date (or blank/invalid) is
    selected so newly added posts sort naturally within the day, while using UTC
    midnight for explicitly backdated or future dates.
    """
    current = (now or datetime.now(UTC)).astimezone(UTC)
    parsed = parse_filter_date(raw_date)
    if parsed is None or parsed.date() == current.date():
        return current
    return parsed


@dataclass
class PageCursor:
    """Pure pagination cursor shared by paginated GUI state models."""

    limit: int
    page: int = 1

    def reset(self) -> None:
        self.page = 1

    def can_go_prev(self) -> bool:
        return self.page > 1

    def can_go_next(self, current_result_count: int) -> bool:
        return self.limit > 0 and current_result_count >= self.limit

    def prev(self) -> bool:
        if not self.can_go_prev():
            return False
        self.page -= 1
        return True

    def next(self) -> None:
        self.page += 1


@dataclass
class PostFilterValues:
    origins: list[PostOrigin] = field(default_factory=list)
    statuses: list[PostStatus] = field(default_factory=list)
    date_from: str = ""
    date_to: str = ""

    @property
    def has_active(self) -> bool:
        return bool(
            self.origins
            or self.statuses
            or self.date_from.strip()
            or self.date_to.strip()
        )

    @property
    def has_date_filter(self) -> bool:
        return bool(self.date_from.strip() or self.date_to.strip())

    @property
    def has_origin_status_filter(self) -> bool:
        return bool(self.origins or self.statuses)

    def to_date_bounds(self) -> tuple[datetime | None, datetime | None]:
        """Parse date_from and date_to (end-of-day UTC) into query bounds."""
        return (
            parse_filter_date(self.date_from),
            parse_filter_date(self.date_to, end_of_day=True),
        )


def filter_posts_by_text(
    posts: list[Post],
    query: str,
    *,
    limit: int | None = None,
    empty_returns_all: bool = True,
) -> list[Post]:
    needle = query.strip().lower()
    if not needle:
        if not empty_returns_all:
            return []
        return posts[:limit] if limit is not None else posts
    matches = [
        p
        for p in posts
        if needle in p.body.lower() or any(needle in tag.lower() for tag in p.hashtags)
    ]
    return matches[:limit] if limit is not None else matches


def find_textarea_js(editor_id: int) -> str:
    """Build JS resolving the underlying HTML textarea element for a NiceGUI textarea."""
    return (
        f"const comp = getElement({editor_id}); "
        "const el = comp?.$refs?.qRef?.$refs?.input "
        "|| comp?.$refs?.qRef?.$el?.querySelector('textarea') "
        f"|| document.getElementById('c{editor_id}')?.querySelector('textarea');"
    )


def utf16_offset(text: str, codepoint_index: int) -> int:
    """Convert Python codepoint offset to UTF-16 code-unit offset for DOM selections."""
    return len(text[: max(0, codepoint_index)].encode("utf-16-le")) // 2


def toggle_post_sort(
    current_by: PostSortField,
    current_dir: SortDirection,
    target_by: PostSortField,
) -> tuple[PostSortField, SortDirection]:
    if current_by == target_by:
        next_dir = (
            SortDirection.ASC
            if current_dir == SortDirection.DESC
            else SortDirection.DESC
        )
        return target_by, next_dir
    return target_by, SortDirection.DESC


NotifyTone = Literal["positive", "negative", "warning", "info", "ongoing"]

_DEFAULT_NOTIFY_TIMEOUT_MS: dict[NotifyTone | None, int] = {
    "positive": 3500,
    "info": 3500,
    "warning": 6000,
    "negative": 6000,
    "ongoing": 0,
    None: 3500,
}


def build_notify_options(
    *,
    type: NotifyTone | None = None,
    timeout: int | None = None,
    close_button: bool | str = "×",
    classes: str | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Build Quasar Notify options for non-invasive, dismissible top-left toasts."""
    merged_classes = f"lips-toast {classes}".strip() if classes else "lips-toast"
    options: dict[str, Any] = {
        "position": "top-left",
        "close_button": close_button,
        "timeout": _DEFAULT_NOTIFY_TIMEOUT_MS[type] if timeout is None else timeout,
        "classes": merged_classes,
    }
    if type is not None:
        options["type"] = type
    options.update(kwargs)
    return options


GITHUB_REPO_SLUG = "ADarko22/linkedin-post-studio"
GITHUB_REPO_URL = f"https://github.com/{GITHUB_REPO_SLUG}"
_STAR_CACHE_TTL_SEC = 600.0
_STAR_COUNT_CACHE: dict[str, tuple[float, int]] = {}


def format_star_count(count: int) -> str:
    """Format GitHub star counts compactly for the header badge (e.g. 1250 -> '1.2k')."""
    if count >= 1000:
        compact = f"{count / 1000:.1f}".removesuffix(".0")
        return f"{compact}k"
    return str(count)


def fetch_github_star_count(
    repo: str = GITHUB_REPO_SLUG, *, timeout: float = 3.0
) -> int | None:
    """Fetch public GitHub stargazer count with a 10-minute in-memory TTL cache.

    Caching avoids hitting GitHub's unauthenticated rate limit (60 req/hr/IP) on
    page refreshes, and failures return ``None`` silently so offline or firewalled
    sessions still render the Star button cleanly without blocking startup.
    """
    now = time.monotonic()
    cached = _STAR_COUNT_CACHE.get(repo)
    if cached is not None and (now - cached[0]) < _STAR_CACHE_TTL_SEC:
        return cached[1]
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "linkedin-post-studio",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        count = int(payload["stargazers_count"])
    except Exception:
        return None
    _STAR_COUNT_CACHE[repo] = (now, count)
    return count
