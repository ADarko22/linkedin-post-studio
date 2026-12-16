from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlsplit

from linkedin_idea_to_post.adapters.ai_workflow.llm_errors import format_llm_error
from linkedin_idea_to_post.adapters.ai_workflow.researcher_crew import (
    CrewaiSearchTool,
    ResearcherCrew,
    TrendResearchOutput,
)
from linkedin_idea_to_post.domain.trends import (
    TrendItem,
    TrendResearcher,
    TrendResearchError,
    TrendResearchRequest,
    TrendResearchResult,
    TrendSearchTool,
)

logger = logging.getLogger(__name__)


def _is_grounded_url(raw_url: str, allowed_urls: set[str]) -> bool:
    cleaned = raw_url.strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        return False
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    return cleaned in allowed_urls


def _sanitize_trend_item(
    item: TrendItem, *, allowed_urls: set[str]
) -> TrendItem | None:
    valid_evidence = [
        ev.model_copy(update={"url": ev.url.strip()})
        for ev in item.evidence
        if _is_grounded_url(ev.url, allowed_urls)
    ]
    url = item.url.strip()
    source_name = item.source_name.strip()
    published_at = item.published_at
    if not _is_grounded_url(url, allowed_urls):
        if not valid_evidence:
            return None
        primary = valid_evidence[0]
        url = primary.url
        source_name = source_name or primary.source_name.strip()
        published_at = published_at or primary.published_at
    return item.model_copy(
        update={
            "url": url,
            "source_name": source_name,
            "published_at": published_at,
            "evidence": valid_evidence,
        }
    )


def _recency_window_text(recency_days: int) -> str:
    if recency_days <= 0:
        return "any time (including older evergreen coverage)"
    return f"roughly the last {recency_days} days"


def _format_sources_summary(request: TrendResearchRequest) -> str:
    parts: list[str] = []
    for source in request.sources:
        cat = source.category.strip()
        label = f" [{cat}]" if cat else ""
        parts.append(f"{source.name}{label} ({source.target})")
    return ", ".join(parts)


def _offline_preview(request: TrendResearchRequest) -> TrendResearchResult:
    sources_summary = _format_sources_summary(request)
    primary = request.sources[0] if request.sources else None
    window = _recency_window_text(request.recency_days)
    item = TrendItem(
        title=f"[Offline preview] Trends for '{request.query}'",
        url=f"https://{primary.target}" if primary else "https://example.com",
        summary=(
            "Offline preview — no web search or LLM call was executed. "
            f"Active sources: {sources_summary} ({window})."
        ),
        source_name=primary.name if primary else "Offline",
        category=primary.category if primary else "",
    )
    return TrendResearchResult(query=request.query, items=[item])


class CrewaiTrendResearcher(TrendResearcher):
    def __init__(
        self,
        llm: Any,
        search_tool: TrendSearchTool,
        *,
        offline: bool = False,
    ) -> None:
        self._llm = llm
        self._search_tool = search_tool
        self._offline = offline

    def research(self, request: TrendResearchRequest) -> TrendResearchResult:
        if self._offline:
            return _offline_preview(request)

        crew_tool = CrewaiSearchTool(search_tool=self._search_tool, request=request)
        inputs: dict[str, Any] = {
            "query": request.query,
            "sources_summary": _format_sources_summary(request),
            "recency_window": _recency_window_text(request.recency_days),
            "max_results": request.max_results,
        }
        model = str(getattr(self._llm, "model", "") or "")

        try:
            crew_output = (
                ResearcherCrew(self._llm, crew_tool).crew().kickoff(inputs=inputs)
            )
        except Exception as exc:
            logger.warning("Trend research failed for model %s", model, exc_info=exc)
            raise TrendResearchError(
                format_llm_error(exc, model=model, operation="Trend research")
            ) from exc

        pydantic_out = getattr(crew_output, "pydantic", None)
        if not isinstance(pydantic_out, TrendResearchOutput):
            raise TrendResearchError(
                "The researcher model returned an unexpected output format. Please try again."
            )

        valid_items = [
            cleaned
            for item in pydantic_out.items
            if (cleaned := _sanitize_trend_item(item, allowed_urls=crew_tool.seen_urls))
            is not None
        ][: request.max_results]
        return TrendResearchResult(
            query=request.query,
            items=valid_items,
            warnings=list(crew_tool.warnings),
        )
