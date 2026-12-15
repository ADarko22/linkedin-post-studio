from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from ddgs import DDGS

from linkedin_idea_to_post.domain.trends import (
    TrendItem,
    TrendResearchRequest,
    TrendResearchResult,
    TrendSearchTool,
)

logger = logging.getLogger(__name__)

# Skip ddgs v9's default wikipedia/grokipedia/mojeek auto-routing and us-en regional bias
# so site:<domain> queries hit high-signal search indexes globally.
_DDG_BACKEND = "duckduckgo,brave,startpage"
_DDG_REGION = "wt-wt"


def _matches_domain(url: str, target: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    cleaned = target.strip()
    parsed_target = urlsplit(cleaned if "://" in cleaned else f"//{cleaned}")
    expected = (parsed_target.hostname or "").lower().removeprefix("www.")
    if not host or not expected:
        return False
    return host == expected or host.endswith(f".{expected}")


def _timelimit_for(recency_days: int) -> str:
    if recency_days <= 1:
        return "d"
    if recency_days <= 7:
        return "w"
    if recency_days <= 31:
        return "m"
    return "y"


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
                target = source.target.strip()
                scoped_query = f"site:{target} {request.query}"
                try:
                    hits = client.text(
                        scoped_query,
                        timelimit=timelimit,
                        max_results=request.max_results,
                        backend=_DDG_BACKEND,
                        region=_DDG_REGION,
                    )
                except Exception:
                    logger.warning(
                        "DuckDuckGo search failed for source '%s' (%s)",
                        source.name,
                        source.target,
                        exc_info=True,
                    )
                    warnings.append(f"{source.name}: could not fetch results.")
                    continue

                for hit in hits or []:
                    title = str(hit.get("title") or "").strip()
                    url = str(hit.get("href") or "").strip()
                    if (
                        not title
                        or not url
                        or url in seen_urls
                        or not _matches_domain(url, target)
                    ):
                        continue
                    seen_urls.add(url)
                    items.append(
                        TrendItem(
                            title=title,
                            url=url,
                            summary=str(hit.get("body") or "").strip(),
                            source_name=source.name,
                        )
                    )

        return TrendResearchResult(
            query=request.query,
            items=items,
            warnings=warnings,
        )
