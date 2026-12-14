from __future__ import annotations

import pytest

from linkedin_idea_to_post.config import TrendsSettings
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
    def __init__(self) -> None:
        self.requests: list[TrendResearchRequest] = []

    def research(self, request: TrendResearchRequest) -> TrendResearchResult:
        self.requests.append(request)
        return TrendResearchResult(
            query=request.query,
            items=[
                TrendItem(
                    title="Sample Trend",
                    url="https://example.com/sample",
                    summary="Concise summary.",
                    source_name=request.sources[0].name,
                )
            ],
        )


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
