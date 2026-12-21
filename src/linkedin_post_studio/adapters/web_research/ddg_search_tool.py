from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from ddgs import DDGS

from linkedin_post_studio.domain.trends import (
    TrendItem,
    TrendResearchRequest,
    TrendResearchResult,
    TrendSearchTool,
    TrendSource,
)

logger = logging.getLogger(__name__)

# Prefer ddgs news engines (dated, reliable on site:<domain> news queries) and fall back to
# web text engines for non-news domains/blogs.
_DDG_NEWS_BACKEND = "bing,duckduckgo"
_DDG_TEXT_BACKEND = "yahoo,duckduckgo,brave,startpage"
_DDG_REGION = "us-en"

_NON_ENGLISH_SUBDOMAINS = frozenset(
    {
        "arabic",
        "ar",
        "fr",
        "de",
        "es",
        "it",
        "pt",
        "ru",
        "zh",
        "ja",
        "ko",
        "tr",
        "fa",
        "nl",
        "pl",
    }
)
_NON_ENGLISH_PATH_PREFIXES = frozenset(
    {
        "arabic",
        "mundo",
        "afrique",
        "russian",
        "zhongwen",
        "persian",
        "turkce",
        "hindi",
        "urdu",
        "portuguese",
    }
)
# Reject titles containing non-Latin scripts (Arabic, Hebrew, Cyrillic, Devanagari, CJK/Kana/Hangul).
_NON_LATIN_SCRIPT_RE = re.compile(
    r"[\u0400-\u04FF\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF"
    r"\u0900-\u097F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]"
)


def _is_english_hit(url: str, title: str) -> bool:
    parsed = urlsplit(url)
    host_labels = (parsed.hostname or "").lower().split(".")
    if len(host_labels) > 2 and host_labels[0] in _NON_ENGLISH_SUBDOMAINS:
        return False
    first_segment = parsed.path.lstrip("/").split("/", 1)[0].lower()
    if first_segment in _NON_ENGLISH_PATH_PREFIXES:
        return False
    return _NON_LATIN_SCRIPT_RE.search(title) is None


def _matches_domain(url: str, target: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    cleaned = target.strip()
    parsed_target = urlsplit(cleaned if "://" in cleaned else f"//{cleaned}")
    expected = (parsed_target.hostname or "").lower().removeprefix("www.")
    if not host or not expected:
        return False
    return host == expected or host.endswith(f".{expected}")


def _timelimit_for(recency_days: int) -> str | None:
    if recency_days <= 0:
        return None
    if recency_days <= 1:
        return "d"
    if recency_days <= 7:
        return "w"
    if recency_days <= 31:
        return "m"
    return "y"


def _extract_on_domain_hits(
    hits: list[dict[str, Any]] | None,
    *,
    source: TrendSource,
    seen_urls: set[str],
) -> list[TrendItem]:
    items: list[TrendItem] = []
    for hit in hits or []:
        title = str(hit.get("title") or "").strip()
        # ddgs.news uses "url" while ddgs.text uses "href".
        url = str(hit.get("url") or hit.get("href") or "").strip()
        if (
            not title
            or not url
            or url in seen_urls
            or not _matches_domain(url, source.target)
            or not _is_english_hit(url, title)
        ):
            continue
        seen_urls.add(url)
        published_at = str(hit.get("date") or "").strip() or None
        items.append(
            TrendItem(
                title=title,
                url=url,
                summary=str(hit.get("body") or "").strip(),
                source_name=source.name,
                published_at=published_at,
                category=source.category.strip(),
            )
        )
    return items


def _search_source(
    client: Any,
    *,
    source: TrendSource,
    scoped_query: str,
    timelimit: str | None,
    max_results: int,
    seen_urls: set[str],
) -> tuple[list[TrendItem], bool]:
    attempts = (
        ("news", client.news, _DDG_NEWS_BACKEND),
        ("text", client.text, _DDG_TEXT_BACKEND),
    )
    had_success = False
    for kind, method, backend in attempts:
        try:
            hits = method(
                scoped_query,
                timelimit=timelimit,
                max_results=max_results,
                backend=backend,
                region=_DDG_REGION,
            )
        except Exception:
            logger.warning(
                "DuckDuckGo %s search failed for source '%s' (%s)",
                kind,
                source.name,
                source.target,
                exc_info=True,
            )
            continue
        had_success = True
        items = _extract_on_domain_hits(hits, source=source, seen_urls=seen_urls)
        if items:
            return items, False
    return [], not had_success


class DuckDuckGoSearchTool(TrendSearchTool):
    def __init__(self, client_factory: Callable[[], Any] = DDGS) -> None:
        self._client_factory = client_factory

    def search(self, request: TrendResearchRequest) -> TrendResearchResult:
        items: list[TrendItem] = []
        warnings: list[str] = []
        seen_urls: set[str] = set()
        timelimit = _timelimit_for(request.recency_days)

        with self._client_factory() as client:
            for source in request.sources:
                scoped_query = f"site:{source.target.strip()} {request.query}"
                found, failed = _search_source(
                    client,
                    source=source,
                    scoped_query=scoped_query,
                    timelimit=timelimit,
                    max_results=request.max_results,
                    seen_urls=seen_urls,
                )
                if failed:
                    warnings.append(f"{source.name}: could not fetch results.")
                    continue
                items.extend(found)

        if request.sources and len(warnings) == len(request.sources):
            warnings = [
                "Could not fetch results from any selected source. "
                "Check your internet connection and try again."
            ]

        return TrendResearchResult(
            query=request.query,
            items=items,
            warnings=warnings,
        )
