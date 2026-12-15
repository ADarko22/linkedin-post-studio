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


def _has_http_url(item: TrendItem) -> bool:
    parsed = urlsplit(item.url.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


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
    item = TrendItem(
        title=f"[Offline preview] Trends for '{request.query}'",
        url=f"https://{primary.target}" if primary else "https://example.com",
        summary=(
            "Offline preview — no web search or LLM call was executed. "
            f"Active sources: {sources_summary} (last {request.recency_days} days)."
        ),
        source_name=primary.name if primary else "Offline",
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
            "recency_days": request.recency_days,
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

        valid_items = [item for item in pydantic_out.items if _has_http_url(item)][
            : request.max_results
        ]
        return TrendResearchResult(
            query=request.query,
            items=valid_items,
            warnings=list(crew_tool.warnings),
        )
