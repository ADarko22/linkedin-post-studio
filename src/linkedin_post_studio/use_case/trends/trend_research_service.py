from __future__ import annotations

from collections.abc import Callable, Sequence
from threading import Event
from typing import Protocol

from linkedin_post_studio.domain.embedding import EmbeddingGenerator
from linkedin_post_studio.domain.trends import (
    TrendItem,
    TrendResearcher,
    TrendResearchError,
    TrendResearchRequest,
    TrendResearchResult,
    TrendSource,
)
from linkedin_post_studio.use_case.trends.ranking import rank_trends_by_relevance


class TrendsSettingsProtocol(Protocol):
    """Minimal configuration contract required to run trend research."""

    @property
    def max_results(self) -> int: ...

    @property
    def recency_days(self) -> int: ...

    @property
    def sources(self) -> list[TrendSource]: ...


_EMPTY_QUERY_ERROR = "Research query cannot be empty."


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

    def _rank_if_needed(
        self,
        items: list[TrendItem],
        query: str,
        *,
        on_progress: Callable[[str], None] | None = None,
    ) -> list[TrendItem]:
        if self._embedding_generator is None or len(items) <= 1:
            return items
        if on_progress is not None:
            on_progress("Ranking trends by relevance...")
        return rank_trends_by_relevance(items, query, self._embedding_generator)

    def research(
        self,
        query: str,
        *,
        source_names: Sequence[str] | None = None,
        categories: Sequence[str] | None = None,
        max_results: int | None = None,
        recency_days: int | None = None,
    ) -> TrendResearchResult:
        cleaned_query = query.strip()
        if not cleaned_query:
            raise TrendResearchError(_EMPTY_QUERY_ERROR)

        sources = self._select_sources(source_names, categories)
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
        ranked = self._rank_if_needed(list(result.items), cleaned_query)
        return result.model_copy(update={"items": ranked})

    def research_groups(
        self,
        groups: Sequence[tuple[str, str]],
        *,
        full_query: str,
        max_results: int | None = None,
        recency_days: int | None = None,
        cancel_event: Event | None = None,
        partial_items: dict[str, TrendItem] | None = None,
        on_progress: Callable[[str], None] | None = None,
    ) -> TrendResearchResult:
        """Research one or more (category, query) groups, failing fast on invalid areas."""
        cleaned_full = full_query.strip()
        if not groups or not cleaned_full:
            raise TrendResearchError(_EMPTY_QUERY_ERROR)

        resolved_max = (
            max_results if max_results is not None else self._settings.max_results
        )
        resolved_days = (
            recency_days if recency_days is not None else self._settings.recency_days
        )
        # Validate every group up front so a misconfigured area never wastes earlier calls.
        requests = self._build_group_requests(groups, resolved_max, resolved_days)
        items, warnings = self._collect_group_results(
            requests,
            cancel_event=cancel_event,
            partial_items=partial_items,
            on_progress=on_progress,
        )
        items = self._rank_if_needed(items, cleaned_full, on_progress=on_progress)
        return TrendResearchResult(query=cleaned_full, items=items, warnings=warnings)

    def _build_group_requests(
        self,
        groups: Sequence[tuple[str, str]],
        max_results: int,
        recency_days: int,
    ) -> list[TrendResearchRequest]:
        requests: list[TrendResearchRequest] = []
        for category, group_query in groups:
            cleaned_group = group_query.strip()
            if not cleaned_group:
                raise TrendResearchError(_EMPTY_QUERY_ERROR)
            sources = self._select_sources(
                None, [category] if category.strip() else None
            )
            requests.append(
                TrendResearchRequest(
                    query=cleaned_group,
                    sources=sources,
                    max_results=max_results,
                    recency_days=recency_days,
                )
            )
        return requests

    @staticmethod
    def _merge_group_items(
        res_items: Sequence[TrendItem],
        seen_urls: set[str],
        items: list[TrendItem],
        partial_items: dict[str, TrendItem] | None,
    ) -> None:
        for item in res_items:
            key = item.url.strip().casefold()
            if key not in seen_urls:
                seen_urls.add(key)
                items.append(item)
            if partial_items is not None:
                # Synthesized briefs supersede raw search hits for the same URL.
                partial_items[key] = item

    def _collect_group_results(
        self,
        requests: Sequence[TrendResearchRequest],
        *,
        cancel_event: Event | None = None,
        partial_items: dict[str, TrendItem] | None = None,
        on_progress: Callable[[str], None] | None = None,
    ) -> tuple[list[TrendItem], list[str]]:
        items: list[TrendItem] = []
        warnings: list[str] = []
        seen_urls: set[str] = set()
        total = len(requests)
        for idx, req in enumerate(requests, start=1):
            if cancel_event is not None and cancel_event.is_set():
                break
            if on_progress is not None:
                suffix = f" ({idx}/{total})" if total > 1 else ""
                on_progress(f"Researching '{req.query}'{suffix}...")
            res = self._researcher.research(
                req,
                cancel_event=cancel_event,
                partial_items=partial_items,
                on_progress=on_progress,
            )
            self._merge_group_items(res.items, seen_urls, items, partial_items)
            warnings.extend(w for w in res.warnings if w not in warnings)
        return items, warnings

    def _select_sources(
        self,
        source_names: Sequence[str] | None,
        categories: Sequence[str] | None = None,
    ) -> list[TrendSource]:
        candidates = (
            self._resolve_named_sources(source_names)
            if source_names
            else self._enabled_sources()
        )
        return self._filter_by_categories(candidates, categories)

    def _enabled_sources(self) -> list[TrendSource]:
        enabled = [source for source in self._settings.sources if source.enabled]
        if not enabled:
            raise TrendResearchError(
                "No enabled trend sources configured. Enable at least one source in config."
            )
        return enabled

    def _resolve_named_sources(self, source_names: Sequence[str]) -> list[TrendSource]:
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

    def _filter_by_categories(
        self,
        candidates: list[TrendSource],
        categories: Sequence[str] | None,
    ) -> list[TrendSource]:
        labels = [cat.strip() for cat in (categories or ()) if cat.strip()]
        if not labels:
            return candidates
        wanted = {label.casefold() for label in labels}
        matched = [
            source
            for source in candidates
            if source.category.strip().casefold() in wanted
        ]
        if not matched:
            raise TrendResearchError(
                f"No matching trend sources in area(s): {', '.join(labels)}. "
                "Enable a matching source in config."
            )
        return matched
