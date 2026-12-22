from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from threading import Event
from typing import Any
from urllib.parse import urlsplit

from linkedin_post_studio.adapters.ai_workflow.llm_errors import format_llm_error
from linkedin_post_studio.adapters.ai_workflow.researcher_crew import (
    CrewaiSearchTool,
    ResearcherCrew,
    TrendResearchOutput,
)
from linkedin_post_studio.adapters.web_research.google_news_rss_tool import (
    resolve_trend_item_urls,
)
from linkedin_post_studio.domain.trends import (
    TrendItem,
    TrendResearcher,
    TrendResearchError,
    TrendResearchRequest,
    TrendResearchResult,
    TrendSearchTool,
)

logger = logging.getLogger(__name__)


def _is_grounded_url(raw_url: str, allowed_hits: dict[str, TrendItem]) -> bool:
    cleaned = raw_url.strip()
    if not cleaned or any(ch.isspace() for ch in cleaned):
        return False
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    return cleaned in allowed_hits


def _sanitize_trend_item(
    item: TrendItem, *, allowed_hits: dict[str, TrendItem]
) -> TrendItem | None:
    valid_evidence = []
    for ev in item.evidence:
        ev_url = ev.url.strip()
        if not _is_grounded_url(ev_url, allowed_hits):
            continue
        hit = allowed_hits[ev_url]
        valid_evidence.append(
            ev.model_copy(
                update={
                    "url": ev_url,
                    "source_name": hit.source_name.strip() or ev.source_name.strip(),
                    "published_at": hit.published_at or ev.published_at,
                }
            )
        )

    url = item.url.strip()
    if not _is_grounded_url(url, allowed_hits):
        if not valid_evidence:
            return None
        url = valid_evidence[0].url

    primary_hit = allowed_hits[url]
    # Canonicalize source_name and category from the authoritative raw search hit so
    # LLM formatting drift (e.g. "The Guardian [Culture & Lifestyle]") never leaks into UI.
    return item.model_copy(
        update={
            "url": url,
            "source_name": primary_hit.source_name.strip() or item.source_name.strip(),
            "category": primary_hit.category.strip() or item.category.strip(),
            "published_at": primary_hit.published_at or item.published_at,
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
        url_resolver: Callable[
            [Sequence[TrendItem]], list[TrendItem]
        ] = resolve_trend_item_urls,
    ) -> None:
        self._llm = llm
        self._search_tool = search_tool
        self._offline = offline
        self._url_resolver = url_resolver

    def research(
        self,
        request: TrendResearchRequest,
        *,
        cancel_event: Event | None = None,
        partial_items: dict[str, TrendItem] | None = None,
        on_progress: Callable[[str], None] | None = None,
    ) -> TrendResearchResult:
        if self._offline:
            return _offline_preview(request)

        crew_tool = CrewaiSearchTool(
            search_tool=self._search_tool,
            request=request,
            cancel_event=cancel_event,
            partial_items=partial_items,
            on_progress=on_progress,
        )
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
            if (cleaned := _sanitize_trend_item(item, allowed_hits=crew_tool.seen_hits))
            is not None
        ][: request.max_results]
        if valid_items and on_progress is not None:
            on_progress("Resolving article links...")
        resolved_items = self._url_resolver(valid_items)
        return TrendResearchResult(
            query=request.query,
            items=resolved_items,
            warnings=list(crew_tool.warnings),
        )
