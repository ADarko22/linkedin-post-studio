from __future__ import annotations

import logging
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from linkedin_post_studio.domain.trends import (
    TrendItem,
    TrendResearchRequest,
    TrendResearchResult,
    TrendSearchTool,
    TrendSource,
)
from linkedin_post_studio.resources import load_word_list

logger = logging.getLogger(__name__)

_GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss/search"
# (hl, gl, ceid) regional parameters for English-first Google News search.
_DEFAULT_LOCALE: tuple[str, str, str] = ("en-US", "US", "US:en")
_HTTP_TIMEOUT_SEC = 8.0
_MAX_DOMAINS_PER_QUERY = 6
_MAX_HITS_PER_SEARCH = 20
_USER_AGENT = "Mozilla/5.0 (compatible; LinkedInPostStudio/1.0)"
_FETCH_ERROR_WARNING = (
    "Could not fetch results from Google News. "
    "Check your internet connection and try again."
)

_NON_ENGLISH_SUBDOMAINS = load_word_list("non_english_subdomains.txt")
_NON_ENGLISH_PATH_PREFIXES = load_word_list("non_english_path_prefixes.txt")
# Reject titles containing non-Latin scripts (Arabic, Hebrew, Cyrillic, Devanagari, CJK/Kana/Hangul).
_NON_LATIN_SCRIPT_RE = re.compile(
    r"[\u0400-\u04FF\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF"
    r"\u0900-\u097F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]"
)


def _normalize_domain(target: str) -> str:
    cleaned = target.strip()
    parsed = urlsplit(cleaned if "://" in cleaned else f"//{cleaned}")
    return (parsed.hostname or "").lower().removeprefix("www.")


def _matches_domain(url: str, target: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    expected = _normalize_domain(target)
    if not host or not expected:
        return False
    return host == expected or host.endswith(f".{expected}")


def _is_english_hit(source_url: str, title: str) -> bool:
    parsed = urlsplit(source_url)
    host_labels = (parsed.hostname or "").lower().split(".")
    if len(host_labels) > 2 and host_labels[0] in _NON_ENGLISH_SUBDOMAINS:
        return False
    first_segment = parsed.path.lstrip("/").split("/", 1)[0].lower()
    if first_segment in _NON_ENGLISH_PATH_PREFIXES:
        return False
    return _NON_LATIN_SCRIPT_RE.search(title) is None


def _parse_iso_date(raw_pub_date: str | None) -> str | None:
    if not raw_pub_date or not raw_pub_date.strip():
        return None
    try:
        return parsedate_to_datetime(raw_pub_date.strip()).date().isoformat()
    except (TypeError, ValueError):
        return None


def _strip_publisher_suffix(title: str, publisher: str) -> str:
    suffix = f" - {publisher.strip()}"
    if publisher.strip() and title.endswith(suffix):
        return title[: -len(suffix)].strip()
    return title


def _default_fetch_xml(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT_SEC) as response:
        return bytes(response.read()).decode("utf-8", errors="replace")


def _build_rss_url(
    query: str,
    sources: Sequence[TrendSource],
    *,
    recency_days: int,
    locale: tuple[str, str, str] = _DEFAULT_LOCALE,
) -> str:
    domains = [_normalize_domain(s.target) for s in sources]
    domains = [d for d in dict.fromkeys(domains) if d]
    parts: list[str] = []
    if domains:
        site_expr = " OR ".join(f"site:{d}" for d in domains)
        parts.append(f"({site_expr})" if len(domains) > 1 else site_expr)
    parts.append(query.strip())
    if recency_days > 0:
        parts.append(f"when:{recency_days}d")

    hl, gl, ceid = locale
    params = urllib.parse.urlencode(
        {"q": " ".join(parts), "hl": hl, "gl": gl, "ceid": ceid}
    )
    return f"{_GOOGLE_NEWS_RSS_URL}?{params}"


def _match_source(
    source_url: str, sources: Sequence[TrendSource]
) -> TrendSource | None:
    for source in sources:
        if _matches_domain(source_url, source.target):
            return source
    return None


def _parse_rss_hits(
    xml_text: str,
    *,
    sources: Sequence[TrendSource],
    seen_urls: set[str],
    remaining: int,
) -> list[TrendItem]:
    if remaining <= 0 or not xml_text.strip():
        return []

    root = ET.fromstring(xml_text)
    items: list[TrendItem] = []
    for entry in root.findall("./channel/item"):
        if len(items) >= remaining:
            break
        raw_title = (entry.findtext("title") or "").strip()
        link = (entry.findtext("link") or "").strip()
        source_el = entry.find("source")
        source_url = (
            source_el.attrib.get("url", "").strip() if source_el is not None else ""
        )
        publisher_text = (source_el.text or "").strip() if source_el is not None else ""

        if not raw_title or not link or link in seen_urls or not source_url:
            continue
        matched = _match_source(source_url, sources)
        if matched is None or not _is_english_hit(source_url, raw_title):
            continue

        title = _strip_publisher_suffix(raw_title, publisher_text or matched.name)
        if not title:
            continue
        seen_urls.add(link)
        items.append(
            TrendItem(
                title=title,
                url=link,
                summary="",
                source_name=matched.name,
                published_at=_parse_iso_date(entry.findtext("pubDate")),
                category=matched.category.strip(),
            )
        )
    return items


class GoogleNewsRssSearchTool(TrendSearchTool):
    """Keyless, pure-stdlib Google News RSS search scoped to configured domains."""

    def __init__(
        self,
        fetch_xml: Callable[[str], str] = _default_fetch_xml,
        locale: tuple[str, str, str] = _DEFAULT_LOCALE,
    ) -> None:
        self._fetch_xml = fetch_xml
        self._locale = locale

    def _run_batches(
        self,
        query: str,
        batches: Sequence[Sequence[TrendSource]],
        *,
        recency_days: int,
        hit_cap: int,
    ) -> tuple[list[TrendItem], int]:
        items: list[TrendItem] = []
        seen_urls: set[str] = set()
        failures = 0
        per_batch_cap = max(1, (hit_cap + len(batches) - 1) // max(len(batches), 1))

        for batch in batches:
            remaining = hit_cap - len(items)
            if remaining <= 0:
                break
            url = _build_rss_url(
                query, batch, recency_days=recency_days, locale=self._locale
            )
            try:
                xml_text = self._fetch_xml(url)
                items.extend(
                    _parse_rss_hits(
                        xml_text,
                        sources=batch,
                        seen_urls=seen_urls,
                        remaining=min(remaining, per_batch_cap),
                    )
                )
            except Exception:
                failures += 1
                logger.warning(
                    "Google News RSS search failed for batch (%d sources)",
                    len(batch),
                    exc_info=True,
                )
        return items, failures

    def search(self, request: TrendResearchRequest) -> TrendResearchResult:
        if not request.sources:
            return TrendResearchResult(query=request.query, items=[], warnings=[])

        batches = [
            request.sources[i : i + _MAX_DOMAINS_PER_QUERY]
            for i in range(0, len(request.sources), _MAX_DOMAINS_PER_QUERY)
        ]
        hit_cap = min(max(request.max_results * 2, 10), _MAX_HITS_PER_SEARCH)

        items, failures = self._run_batches(
            request.query, batches, recency_days=request.recency_days, hit_cap=hit_cap
        )
        warnings: list[str] = []

        if failures == len(batches):
            return TrendResearchResult(
                query=request.query,
                items=[],
                warnings=[_FETCH_ERROR_WARNING],
            )

        # If the requested recency window returned no hits, relax once to any time.
        if not items and request.recency_days > 0 and failures == 0:
            items, retry_failures = self._run_batches(
                request.query, batches, recency_days=0, hit_cap=hit_cap
            )
            if items:
                warnings.append(
                    f"No results found in the last {request.recency_days} day(s); "
                    "broadened to any time."
                )
            elif retry_failures == len(batches):
                warnings.append(_FETCH_ERROR_WARNING)

        return TrendResearchResult(query=request.query, items=items, warnings=warnings)
