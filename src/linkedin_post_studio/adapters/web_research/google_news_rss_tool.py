from __future__ import annotations

import base64
import json
import logging
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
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
_GOOGLE_NEWS_ARTICLE_URL = "https://news.google.com/articles"
_GOOGLE_NEWS_BATCHEXECUTE_URL = (
    "https://news.google.com/_/DotsSplashUi/data/batchexecute"
)
# (hl, gl, ceid) regional parameters for English-first Google News search.
_DEFAULT_LOCALE: tuple[str, str, str] = ("en-US", "US", "US:en")
_HTTP_TIMEOUT_SEC = 8.0
_RESOLVE_TIMEOUT_SEC = 5.0
_MAX_DOMAINS_PER_QUERY = 6
_MAX_HITS_PER_SEARCH = 20
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36"
)
_FETCH_ERROR_WARNING = (
    "Could not fetch results from Google News. "
    "Check your internet connection and try again."
)
_SIG_RE = re.compile(r"""data-n-a-sg=["']([^"']+)["']""")
_TS_RE = re.compile(r"""data-n-a-ts=["']([^"']+)["']""")
_LEGACY_URL_RE = re.compile(rb"https?://[^\x00-\x20\x7f-\xff\"'<>]+")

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


def _http_get(url: str, *, timeout: float) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return bytes(response.read()).decode("utf-8", errors="replace")


def _default_fetch_xml(url: str) -> str:
    return _http_get(url, timeout=_HTTP_TIMEOUT_SEC)


def _default_fetch_article_html(url: str) -> str:
    return _http_get(url, timeout=_RESOLVE_TIMEOUT_SEC)


def _default_post_batchexecute(url: str, form_body: bytes) -> str:
    req = urllib.request.Request(
        url,
        data=form_body,
        headers={
            "User-Agent": _USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=_RESOLVE_TIMEOUT_SEC) as response:
        return bytes(response.read()).decode("utf-8", errors="replace")


def _extract_google_news_token(url: str) -> str | None:
    parsed = urlsplit(url.strip())
    if (parsed.hostname or "").lower() != "news.google.com":
        return None
    segments = [seg for seg in parsed.path.split("/") if seg]
    for marker in ("articles", "read"):
        if marker in segments:
            idx = segments.index(marker)
            if idx + 1 < len(segments):
                return segments[idx + 1]
    return None


def _is_direct_publisher_url(url: str) -> bool:
    parsed = urlsplit(url.strip())
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme in {"http", "https"} and bool(host) and host != "news.google.com"
    )


def _try_decode_legacy_token(token: str) -> str | None:
    padded = token + "=" * (-len(token) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii"))
    except ValueError:
        return None
    if b"AU_yqL" in decoded:
        return None
    match = _LEGACY_URL_RE.search(decoded)
    if match is None:
        return None
    candidate = match.group(0).decode("utf-8", errors="ignore").strip()
    return candidate if _is_direct_publisher_url(candidate) else None


def _parse_json_list(raw: str) -> list[object] | None:
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, list) else None


def _extract_url_from_rpc_frame(frame: object) -> str | None:
    if (
        not isinstance(frame, list)
        or len(frame) < 3
        or frame[0] != "wrb.fr"
        or frame[1] != "Fbv4je"
        or not isinstance(frame[2], str)
    ):
        return None
    inner = _parse_json_list(frame[2])
    if inner is None or len(inner) < 2:
        return None
    candidate = str(inner[1]).strip()
    return candidate if _is_direct_publisher_url(candidate) else None


def _parse_batchexecute_url(raw_response: str) -> str | None:
    """Extract the canonical publisher URL from a multi-frame Google batchexecute response."""
    for line in raw_response.splitlines():
        stripped = line.strip()
        if not stripped.startswith("["):
            continue
        outer = _parse_json_list(stripped)
        if outer is None:
            continue
        for frame in outer:
            if candidate := _extract_url_from_rpc_frame(frame):
                return candidate
    return None


def resolve_google_news_url(
    url: str,
    *,
    fetch_html: Callable[[str], str] = _default_fetch_article_html,
    post_rpc: Callable[[str, bytes], str] = _default_post_batchexecute,
) -> str:
    """Resolve a Google News RSS redirect URL to its canonical publisher article URL."""
    cleaned = url.strip()
    token = _extract_google_news_token(cleaned)
    if not token:
        return cleaned

    if legacy := _try_decode_legacy_token(token):
        return legacy

    try:
        html = fetch_html(f"{_GOOGLE_NEWS_ARTICLE_URL}/{token}")
        sig_match = _SIG_RE.search(html)
        ts_match = _TS_RE.search(html)
        if sig_match is None or ts_match is None:
            return cleaned

        rpc_args = [
            "garturlreq",
            [
                [
                    "X",
                    "X",
                    ["X", "X"],
                    None,
                    None,
                    1,
                    1,
                    "US:en",
                    None,
                    1,
                    None,
                    None,
                    None,
                    None,
                    None,
                    0,
                    1,
                ],
                "X",
                "X",
                1,
                [1, 1, 1],
                1,
                1,
                None,
                0,
                0,
                None,
                0,
            ],
            token,
            ts_match.group(1),
            sig_match.group(1),
        ]
        envelope = [[["Fbv4je", json.dumps(rpc_args, separators=(",", ":"))]]]
        form_body = urllib.parse.urlencode(
            {"f.req": json.dumps(envelope, separators=(",", ":"))}
        ).encode("utf-8")
        raw_response = post_rpc(_GOOGLE_NEWS_BATCHEXECUTE_URL, form_body)
        if resolved := _parse_batchexecute_url(raw_response):
            return resolved
    except Exception:
        logger.debug("Could not resolve Google News URL %s", cleaned, exc_info=True)
    return cleaned


def resolve_trend_item_urls(
    items: Sequence[TrendItem],
    *,
    resolver: Callable[[str], str] = resolve_google_news_url,
    max_workers: int = 4,
) -> list[TrendItem]:
    """Concurrently resolve unique Google News redirect URLs on synthesized TrendItems."""
    if not items:
        return []

    unique_urls: list[str] = []
    seen: set[str] = set()
    for item in items:
        for candidate in (item.url, *(ev.url for ev in item.evidence)):
            cleaned = candidate.strip()
            if cleaned and cleaned not in seen and _extract_google_news_token(cleaned):
                seen.add(cleaned)
                unique_urls.append(cleaned)

    if not unique_urls:
        return list(items)

    with ThreadPoolExecutor(max_workers=min(max_workers, len(unique_urls))) as pool:
        resolved_map = dict(
            zip(unique_urls, pool.map(resolver, unique_urls), strict=True)
        )

    updated_items: list[TrendItem] = []
    for item in items:
        new_url = resolved_map.get(item.url.strip(), item.url)
        new_evidence = [
            ev.model_copy(update={"url": resolved_map.get(ev.url.strip(), ev.url)})
            for ev in item.evidence
        ]
        updated_items.append(
            item.model_copy(update={"url": new_url, "evidence": new_evidence})
        )
    return updated_items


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


def _parse_rss_entry(
    entry: ET.Element,
    sources: Sequence[TrendSource],
    seen_urls: set[str],
) -> TrendItem | None:
    raw_title = (entry.findtext("title") or "").strip()
    link = (entry.findtext("link") or "").strip()
    source_el = entry.find("source")
    source_url = (
        source_el.attrib.get("url", "").strip() if source_el is not None else ""
    )
    if not raw_title or not link or link in seen_urls or not source_url:
        return None

    matched = _match_source(source_url, sources)
    if matched is None or not _is_english_hit(source_url, raw_title):
        return None

    publisher_text = (source_el.text or "").strip() if source_el is not None else ""
    title = _strip_publisher_suffix(raw_title, publisher_text or matched.name)
    if not title:
        return None

    seen_urls.add(link)
    return TrendItem(
        title=title,
        url=link,
        summary="",
        source_name=matched.name,
        published_at=_parse_iso_date(entry.findtext("pubDate")),
        category=matched.category.strip(),
    )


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
        if item := _parse_rss_entry(entry, sources, seen_urls):
            items.append(item)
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
