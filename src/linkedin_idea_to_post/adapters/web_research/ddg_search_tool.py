from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from ddgs import DDGS
from ddgs.exceptions import DDGSException

from linkedin_idea_to_post.domain.trends import (
    TrendItem,
    TrendResearchRequest,
    TrendResearchResult,
    TrendSearchTool,
)

logger = logging.getLogger(__name__)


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
                scoped_query = f"site:{source.target} {request.query}"
                try:
                    hits = client.text(
                        scoped_query,
                        timelimit=timelimit,
                        max_results=request.max_results,
                    )
                except Exception as exc:
                    # ddgs raises DDGSException("No results found.") on empty search results.
                    if (
                        isinstance(exc, DDGSException)
                        and "no results found" in str(exc).lower()
                    ):
                        continue
                    logger.warning(
                        "DuckDuckGo search failed for source '%s' (%s): %s",
                        source.name,
                        source.target,
                        exc,
                    )
                    warnings.append(f"{source.name}: could not fetch results.")
                    continue

                for hit in hits or []:
                    title = str(hit.get("title") or "").strip()
                    url = str(hit.get("href") or "").strip()
                    if not title or not url or url in seen_urls:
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
