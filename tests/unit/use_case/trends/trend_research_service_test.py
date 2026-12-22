from __future__ import annotations

from collections.abc import Sequence
from threading import Event

import pytest

from linkedin_post_studio.config import TrendsSettings
from linkedin_post_studio.domain.embedding import TextEmbedding
from linkedin_post_studio.domain.post import Post, PostEmbedding
from linkedin_post_studio.domain.trends import (
    TrendItem,
    TrendResearchError,
    TrendResearchRequest,
    TrendResearchResult,
    TrendSource,
)
from linkedin_post_studio.use_case.trends.trend_research_service import (
    TrendResearchService,
)


class _FakeResearcher:
    def __init__(
        self,
        *,
        items: list[TrendItem] | None = None,
        warnings: list[str] | None = None,
    ) -> None:
        self.requests: list[TrendResearchRequest] = []
        self._items = items
        self._warnings = list(warnings or [])

    def research(
        self,
        request: TrendResearchRequest,
        *,
        cancel_event: Event | None = None,
        partial_items: dict[str, TrendItem] | None = None,
        on_progress: object = None,
    ) -> TrendResearchResult:
        self.requests.append(request)
        items = (
            list(self._items)
            if self._items is not None
            else [
                TrendItem(
                    title="Sample Trend",
                    url="https://example.com/sample",
                    summary="Concise summary.",
                    source_name=request.sources[0].name,
                )
            ]
        )
        return TrendResearchResult(
            query=request.query,
            items=items,
            warnings=list(self._warnings),
        )


class _FakeEmbeddingGenerator:
    def __init__(self, vectors_by_marker: dict[str, list[float]]) -> None:
        self._vectors = vectors_by_marker

    def generate(self, post: Post) -> PostEmbedding:
        raise NotImplementedError

    def embed_text(self, text: str) -> TextEmbedding:
        raise NotImplementedError

    def embed_texts(self, texts: Sequence[str]) -> list[TextEmbedding]:
        return [self._embed(text) for text in texts]

    def _embed(self, text: str) -> TextEmbedding:
        for marker, vector in self._vectors.items():
            if marker in text:
                return TextEmbedding(
                    vector=vector,
                    embedding_model="fake",
                    dimensions=len(vector),
                )
        return TextEmbedding(vector=[0.0, 1.0], embedding_model="fake", dimensions=2)


def _settings_with_sources() -> TrendsSettings:
    return TrendsSettings(
        max_results=5,
        recency_days=30,
        sources=[
            TrendSource(name="TechCrunch", target="techcrunch.com", enabled=True),
            TrendSource(name="Martin Fowler", target="martinfowler.com", enabled=True),
            TrendSource(name="arXiv", target="arxiv.org", enabled=False),
        ],
    )


def test_research_rejects_blank_query() -> None:
    researcher = _FakeResearcher()
    service = TrendResearchService(
        settings=_settings_with_sources(), researcher=researcher
    )

    with pytest.raises(TrendResearchError):
        service.research("   ")

    assert researcher.requests == []


def test_research_raises_when_no_sources_are_enabled_or_unknown_source_requested() -> (
    None
):
    disabled_settings = TrendsSettings(
        sources=[TrendSource(name="arXiv", target="arxiv.org", enabled=False)]
    )
    researcher = _FakeResearcher()
    disabled_service = TrendResearchService(
        settings=disabled_settings, researcher=researcher
    )

    with pytest.raises(TrendResearchError):
        disabled_service.research("AI agents")
    assert researcher.requests == []

    service = TrendResearchService(
        settings=_settings_with_sources(), researcher=researcher
    )
    with pytest.raises(TrendResearchError, match="Unknown Blog"):
        service.research("AI agents", source_names=["TechCrunch", "Unknown Blog"])
    assert researcher.requests == []


def test_research_uses_enabled_sources_by_default_and_supports_case_insensitive_overrides() -> (
    None
):
    researcher = _FakeResearcher()
    service = TrendResearchService(
        settings=_settings_with_sources(), researcher=researcher
    )

    default_result = service.research("  AI coding agents  ")
    assert default_result.query == "AI coding agents"
    assert len(researcher.requests) == 1
    default_req = researcher.requests[0]
    assert default_req.query == "AI coding agents"
    assert [s.name for s in default_req.sources] == ["TechCrunch", "Martin Fowler"]
    assert default_req.max_results == 5
    assert default_req.recency_days == 30

    override_result = service.research(
        "AI coding agents",
        source_names=["martin fowler"],
        max_results=2,
        recency_days=7,
    )
    assert len(researcher.requests) == 2
    override_req = researcher.requests[1]
    assert [s.name for s in override_req.sources] == ["Martin Fowler"]
    assert override_req.max_results == 2
    assert override_req.recency_days == 7
    assert override_result.items[0].source_name == "Martin Fowler"


def test_research_ranks_items_semantically_and_preserves_warnings_when_embedder_provided() -> (
    None
):
    off_topic = TrendItem(
        title="Unrelated hardware launch",
        url="https://example.com/hardware",
        summary="New consumer gadgets.",
        source_name="TechCrunch",
    )
    relevant = TrendItem(
        title="Evaluating coding agents",
        url="https://example.com/agents",
        summary="Benchmarks for agentic workflows.",
        source_name="Martin Fowler",
    )
    researcher = _FakeResearcher(
        items=[off_topic, relevant],
        warnings=["Partial timeout on secondary source."],
    )
    embedder = _FakeEmbeddingGenerator(
        {
            "coding agents": [1.0, 0.0],
            "Evaluating coding agents": [0.98, 0.2],
            "Unrelated hardware launch": [0.0, 1.0],
        }
    )
    service = TrendResearchService(
        settings=_settings_with_sources(),
        researcher=researcher,
        embedding_generator=embedder,
    )

    result = service.research("coding agents")

    assert result.query == "coding agents"
    assert [item.title for item in result.items] == [
        "Evaluating coding agents",
        "Unrelated hardware launch",
    ]
    assert result.warnings == ["Partial timeout on secondary source."]


def test_research_filters_enabled_sources_by_categories_and_rejects_unmatched_area() -> (
    None
):
    settings = TrendsSettings(
        sources=[
            TrendSource(
                name="Tech.eu", target="tech.eu", category="Technology", enabled=True
            ),
            TrendSource(
                name="BBC News", target="bbc.com", category="Politics", enabled=True
            ),
            TrendSource(
                name="Sky Sports",
                target="skysports.com",
                category="Sports",
                enabled=False,
            ),
        ]
    )
    researcher = _FakeResearcher()
    service = TrendResearchService(settings=settings, researcher=researcher)

    service.research("AI agents", categories=["technology"])
    assert [s.name for s in researcher.requests[0].sources] == ["Tech.eu"]

    service.research(
        "AI agents", source_names=["Tech.eu", "BBC News"], categories=["Politics"]
    )
    assert [s.name for s in researcher.requests[1].sources] == ["BBC News"]

    with pytest.raises(TrendResearchError, match="Sports"):
        service.research("Champions League", categories=["Sports"])
    with pytest.raises(TrendResearchError, match="Technology"):
        service.research("AI", source_names=["BBC News"], categories=["Technology"])
    assert len(researcher.requests) == 2


def test_research_groups_validates_upfront_dedups_and_ranks_once() -> None:
    settings = TrendsSettings(
        sources=[
            TrendSource(
                name="Tech.eu", target="tech.eu", category="Technology", enabled=True
            ),
            TrendSource(
                name="BBC News", target="bbc.com", category="Politics", enabled=True
            ),
            TrendSource(
                name="Sky Sports",
                target="skysports.com",
                category="Sports",
                enabled=False,
            ),
        ]
    )
    shared = TrendItem(
        title="Unrelated digest",
        url="https://bbc.com/shared",
        summary="General recap.",
        source_name="BBC News",
    )
    relevant = TrendItem(
        title="EU AI Act coding agents",
        url="https://tech.eu/agents",
        summary="Direct match for query.",
        source_name="Tech.eu",
    )

    class _GroupedResearcher:
        def __init__(self) -> None:
            self.requests: list[TrendResearchRequest] = []

        def research(
            self,
            request: TrendResearchRequest,
            *,
            cancel_event: Event | None = None,
            partial_items: dict[str, TrendItem] | None = None,
            on_progress: object = None,
        ) -> TrendResearchResult:
            self.requests.append(request)
            if request.query == "EU AI Act":
                return TrendResearchResult(
                    query=request.query,
                    items=[shared],
                    warnings=["Slow source"],
                )
            return TrendResearchResult(
                query=request.query,
                items=[
                    shared.model_copy(update={"url": " HTTPS://BBC.COM/SHARED "}),
                    relevant,
                ],
                warnings=["Slow source"],
            )

    embedder = _FakeEmbeddingGenerator(
        {
            "EU AI Act OR coding agents": [1.0, 0.0],
            "EU AI Act coding agents": [0.99, 0.1],
            "Unrelated digest": [0.0, 1.0],
        }
    )
    researcher = _GroupedResearcher()
    service = TrendResearchService(
        settings=settings, researcher=researcher, embedding_generator=embedder
    )

    # Fail fast before executing any group when any target area has no enabled sources.
    with pytest.raises(TrendResearchError, match="Sports"):
        service.research_groups(
            [("Politics", "EU AI Act"), ("Sports", "football")],
            full_query="EU AI Act OR football",
        )
    assert researcher.requests == []

    result = service.research_groups(
        [("Politics", "EU AI Act"), ("", "coding agents")],
        full_query="EU AI Act OR coding agents",
    )
    assert [s.name for s in researcher.requests[0].sources] == ["BBC News"]
    assert [s.name for s in researcher.requests[1].sources] == ["Tech.eu", "BBC News"]
    assert [item.title for item in result.items] == [
        "EU AI Act coding agents",
        "Unrelated digest",
    ]
    assert result.warnings == ["Slow source"]

    # Offline / embedding_generator=None skips ranking cleanly.
    offline_service = TrendResearchService(
        settings=settings, researcher=_GroupedResearcher(), embedding_generator=None
    )
    offline_res = offline_service.research_groups(
        [("Politics", "EU AI Act"), ("", "coding agents")],
        full_query="EU AI Act OR coding agents",
    )
    assert [item.title for item in offline_res.items] == [
        "Unrelated digest",
        "EU AI Act coding agents",
    ]


def test_research_groups_stops_early_on_cancel_event_and_records_partial_items() -> (
    None
):
    cancel_event = Event()
    partial_items: dict[str, TrendItem] = {}

    class _CancellingResearcher:
        def __init__(self) -> None:
            self.calls = 0

        def research(
            self,
            request: TrendResearchRequest,
            *,
            cancel_event: Event | None = None,
            partial_items: dict[str, TrendItem] | None = None,
            on_progress: object = None,
        ) -> TrendResearchResult:
            self.calls += 1
            item = TrendItem(
                title=f"Brief {self.calls}",
                url=f"https://example.com/{self.calls}",
                summary="Summary",
                source_name="Tech.eu",
            )
            if cancel_event is not None:
                cancel_event.set()
            return TrendResearchResult(query=request.query, items=[item])

    researcher = _CancellingResearcher()
    service = TrendResearchService(
        settings=_settings_with_sources(), researcher=researcher
    )

    result = service.research_groups(
        [("", "first topic"), ("", "second topic")],
        full_query="first topic OR second topic",
        cancel_event=cancel_event,
        partial_items=partial_items,
    )

    assert researcher.calls == 1
    assert [item.title for item in result.items] == ["Brief 1"]
    assert list(partial_items.values()) == result.items
