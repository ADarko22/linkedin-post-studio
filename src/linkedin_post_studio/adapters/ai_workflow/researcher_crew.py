from __future__ import annotations

from collections.abc import Callable
from threading import Event
from typing import Any, ClassVar, cast

from crewai import Agent, BaseLLM, Crew, Process, Task
from crewai.project import CrewBase, agent, crew, task
from crewai.tools import BaseTool
from pydantic import BaseModel, Field, PrivateAttr

from linkedin_post_studio.adapters.ai_workflow.ephemeral_crew import EphemeralCrew
from linkedin_post_studio.domain.trends import (
    TrendItem,
    TrendResearchRequest,
    TrendSearchTool,
    TrendSource,
)


class TrendResearchOutput(BaseModel):
    """Structured output returned by the trend researcher task."""

    items: list[TrendItem] = Field(default_factory=list)


class _SearchSourcesArgs(BaseModel):
    search_query: str = Field(
        description=(
            "1 focused topic using 2-4 plain unquoted keywords (for example, search "
            "'A' and 'B' in separate calls instead of combining OR clauses, quotes, or "
            "passing multi-sentence prose)."
        )
    )
    source_names: list[str] | None = Field(
        default=None,
        description=(
            "Optional subset of configured source names or area categories from <sources> "
            "most relevant to this topic (for example ['Tech.eu', 'Ars Technica'] for "
            "tech topics). Omit to search all configured sources."
        ),
    )


class CrewaiSearchTool(BaseTool):
    """CrewAI BaseTool bridge around TrendSearchTool with call capping and warning tracking."""

    name: str = "search_trend_sources"
    description: str = (
        "Search the configured trend sources for recent articles matching a query. "
        "Returns titles, exact URLs, source names, and summaries."
    )
    args_schema: type[BaseModel] = _SearchSourcesArgs
    warnings: list[str] = Field(default_factory=list)
    seen_hits: dict[str, TrendItem] = Field(default_factory=dict)

    _search_tool: TrendSearchTool = PrivateAttr()
    _request: TrendResearchRequest = PrivateAttr()
    _max_calls: int = PrivateAttr(default=3)
    _calls: int = PrivateAttr(default=0)
    _cancel_event: Event | None = PrivateAttr(default=None)
    _partial_items: dict[str, TrendItem] | None = PrivateAttr(default=None)
    _on_progress: Callable[[str], None] | None = PrivateAttr(default=None)

    def __init__(
        self,
        search_tool: TrendSearchTool,
        request: TrendResearchRequest,
        max_calls: int = 3,
        *,
        cancel_event: Event | None = None,
        partial_items: dict[str, TrendItem] | None = None,
        on_progress: Callable[[str], None] | None = None,
    ) -> None:
        # Pydantic resolves class defaults for BaseTool's required fields at runtime.
        super().__init__()  # type: ignore[call-arg]
        self._search_tool = search_tool
        self._request = request
        self._max_calls = max_calls
        self._calls = 0
        self._cancel_event = cancel_event
        self._partial_items = partial_items
        self._on_progress = on_progress

    def _resolve_call_sources(
        self, source_names: list[str] | None
    ) -> list[TrendSource]:
        wanted = {
            name.strip().removeprefix("[").removesuffix("]").strip().casefold()
            for name in (source_names or ())
            if name.strip()
        }
        wanted.discard("")
        if not wanted:
            return self._request.sources
        matched = [
            source
            for source in self._request.sources
            if source.name.strip().casefold() in wanted
            or source.category.strip().casefold() in wanted
        ]
        return matched or self._request.sources

    def _run(self, search_query: str, source_names: list[str] | None = None) -> str:
        if self._cancel_event is not None and self._cancel_event.is_set():
            return "Search stopped by user. Return what you have gathered so far."
        # Cap tool calls so an over-eager agent cannot loop indefinitely on web searches.
        if self._calls >= self._max_calls:
            return (
                f"Search limit reached (max {self._max_calls} calls). "
                "Synthesize your final findings from the results already gathered."
            )

        self._calls += 1
        query = search_query.strip() or self._request.query
        if self._on_progress is not None:
            self._on_progress(
                f"Searching sources for '{query}' ({self._calls}/{self._max_calls})..."
            )
        sources = self._resolve_call_sources(source_names)
        sub_request = self._request.model_copy(
            update={"query": query, "sources": sources}
        )
        result = self._search_tool.search(sub_request)
        if self._on_progress is not None:
            self._on_progress("Synthesizing trends with AI...")

        for warning in result.warnings:
            if warning not in self.warnings:
                self.warnings.append(warning)

        for item in result.items:
            if url := item.url.strip():
                self.seen_hits.setdefault(url, item)
                if self._partial_items is not None:
                    self._partial_items.setdefault(url.casefold(), item)

        if not result.items:
            return "No results found for this query."

        return _format_search_hits(result.items)


def _format_search_hits(items: list[TrendItem]) -> str:
    lines: list[str] = []
    for idx, item in enumerate(items, start=1):
        lines.append(f"{idx}. {item.title}")
        meta_parts = [f"Source: {item.source_name}"]
        if item.category:
            meta_parts.append(f"Area: {item.category}")
        if item.published_at:
            meta_parts.append(f"Date: {item.published_at}")
        lines.append(f"   {' | '.join(meta_parts)}")
        lines.append(f"   URL: {item.url}")
        if item.summary:
            lines.append(f"   Summary: {item.summary}")
    return "\n".join(lines)


@CrewBase
class ResearcherCrew:
    """Crew that searches configured sources and proposes grounded trend items."""

    agents_config: ClassVar[str | dict[str, Any]] = "config/agents.yaml"
    tasks_config: ClassVar[str | dict[str, Any]] = "config/tasks.yaml"

    def __init__(self, llm: BaseLLM, search_tool: BaseTool) -> None:
        self._llm = llm
        self._search_tool = search_tool

    @agent
    def trend_researcher(self) -> Agent:
        config = cast(dict[str, Any], self.agents_config)
        return Agent(
            config=config["trend_researcher"],
            tools=[self._search_tool],
            max_iter=4,
            max_retry_limit=0,
            max_execution_time=90,
            verbose=True,
            llm=self._llm,
        )

    @task
    def research_trends(self) -> Task:
        config = cast(dict[str, Any], self.tasks_config)
        # Bind agent in code rather than tasks.yaml because multiple crews share tasks.yaml
        # and @CrewBase eagerly resolves every task's YAML `agent:` entry on init.
        return Task(
            config=config["research_trends"],
            agent=self.trend_researcher(),  # type: ignore[call-arg]
            output_pydantic=TrendResearchOutput,
        )

    @crew
    def crew(self) -> Crew:
        return EphemeralCrew(
            agents=[self.trend_researcher()],  # type: ignore[call-arg]
            tasks=[self.research_trends()],  # type: ignore[call-arg]
            process=Process.sequential,
            verbose=True,
        )
