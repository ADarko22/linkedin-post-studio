from __future__ import annotations

from collections.abc import Sequence

import pytest

from linkedin_idea_to_post.config import TrendsSettings
from linkedin_idea_to_post.domain.embedding import TextEmbedding
from linkedin_idea_to_post.domain.post import Post, PostEmbedding
from linkedin_idea_to_post.domain.trends import (
    TrendItem,
    TrendResearchError,
    TrendResearchRequest,
    TrendResearchResult,
    TrendSource,
)
from linkedin_idea_to_post.use_case.trends.trend_research_service import (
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

    def research(self, request: TrendResearchRequest) -> TrendResearchResult:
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
