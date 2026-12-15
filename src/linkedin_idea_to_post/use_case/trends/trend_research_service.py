from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from linkedin_idea_to_post.domain.embedding import EmbeddingGenerator
from linkedin_idea_to_post.domain.trends import (
    TrendResearcher,
    TrendResearchError,
    TrendResearchRequest,
    TrendResearchResult,
    TrendSource,
)
from linkedin_idea_to_post.use_case.trends.ranking import rank_trends_by_relevance


class TrendsSettingsProtocol(Protocol):
    """Minimal configuration contract required to run trend research."""

    @property
    def max_results(self) -> int: ...

    @property
    def recency_days(self) -> int: ...

    @property
    def sources(self) -> list[TrendSource]: ...


class TrendResearchService:
    def __init__(
        self,
        researcher: TrendResearcher,
        settings: TrendsSettingsProtocol,
        embedding_generator: EmbeddingGenerator | None = None,
    ) -> None:
        self._researcher = researcher
        self._settings = settings
        self._embedding_generator = embedding_generator

    def research(
        self,
        query: str,
        *,
        source_names: Sequence[str] | None = None,
        max_results: int | None = None,
        recency_days: int | None = None,
    ) -> TrendResearchResult:
        cleaned_query = query.strip()
        if not cleaned_query:
            raise TrendResearchError("Research query cannot be empty.")

        sources = self._select_sources(source_names)
        request = TrendResearchRequest(
            query=cleaned_query,
            sources=sources,
            max_results=max_results
            if max_results is not None
            else self._settings.max_results,
            recency_days=recency_days
            if recency_days is not None
            else self._settings.recency_days,
        )
        result = self._researcher.research(request)
        if self._embedding_generator is not None and len(result.items) > 1:
            ranked = rank_trends_by_relevance(
                result.items,
                cleaned_query,
                self._embedding_generator,
            )
            return result.model_copy(update={"items": ranked})
        return result

    def _select_sources(self, source_names: Sequence[str] | None) -> list[TrendSource]:
        if not source_names:
            enabled = [source for source in self._settings.sources if source.enabled]
            if not enabled:
                raise TrendResearchError(
                    "No enabled trend sources configured. Enable at least one source in config."
                )
            return enabled

        by_name = {source.name.casefold(): source for source in self._settings.sources}
        selected: list[TrendSource] = []
        seen: set[str] = set()
        missing: list[str] = []

        for raw_name in source_names:
            key = raw_name.strip().casefold()
            source = by_name.get(key)
            if source is None:
                missing.append(raw_name)
            elif key not in seen:
                seen.add(key)
                selected.append(source)

        if missing:
            raise TrendResearchError(f"Unknown trend source(s): {', '.join(missing)}.")

        return selected
