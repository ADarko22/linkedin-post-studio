from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest

from linkedin_idea_to_post.adapters.ai_workflow import crewai_trend_researcher as mod
from linkedin_idea_to_post.adapters.ai_workflow.crewai_trend_researcher import (
    CrewaiTrendResearcher,
)
from linkedin_idea_to_post.adapters.ai_workflow.researcher_crew import (
    CrewaiSearchTool,
    TrendResearchOutput,
)
from linkedin_idea_to_post.domain.trends import (
    TrendItem,
    TrendResearchError,
    TrendResearchRequest,
    TrendResearchResult,
    TrendSource,
)


def _sample_request(max_results: int = 4) -> TrendResearchRequest:
    return TrendResearchRequest(
        query="AI coding agents",
        sources=[
            TrendSource(
                name="TechCrunch", target="techcrunch.com", category="Technology"
            ),
            TrendSource(name="Martin Fowler", target="martinfowler.com"),
        ],
        max_results=max_results,
        recency_days=14,
    )


class _FakeSearchTool:
    def __init__(self, result: TrendResearchResult | None = None) -> None:
        self._result = result or TrendResearchResult(query="")
        self.requests: list[TrendResearchRequest] = []

    def search(self, request: TrendResearchRequest) -> TrendResearchResult:
        self.requests.append(request)
        return self._result.model_copy(update={"query": request.query})


def test_crewai_search_tool_delegates_formats_hits_collects_warnings_and_caps_calls() -> (
    None
):
    item = TrendItem(
        title="Coding Agents Go Mainstream",
        url="https://techcrunch.com/coding-agents",
        summary="Adoption surged across engineering teams.",
        source_name="TechCrunch",
    )
    fake_tool = _FakeSearchTool(
        TrendResearchResult(
            query="AI coding agents",
            items=[item],
            warnings=["Flaky Source: could not fetch results."],
        )
    )
    request = _sample_request(max_results=4)
    crew_tool = CrewaiSearchTool(search_tool=fake_tool, request=request)

    first_output = crew_tool._run(search_query="AI coding agents")
    assert len(fake_tool.requests) == 1
    assert fake_tool.requests[0].query == "AI coding agents"
    assert fake_tool.requests[0].sources == request.sources
    assert fake_tool.requests[0].max_results == 4
    assert fake_tool.requests[0].recency_days == 14
    assert item.title in first_output
    assert item.url in first_output
    assert item.source_name in first_output
    assert item.summary in first_output
    assert "Flaky Source: could not fetch results." in crew_tool.warnings

    crew_tool._run(search_query="agentic workflows")
    crew_tool._run(search_query="coding agent benchmarks")
    assert len(fake_tool.requests) == 3
    assert crew_tool.warnings == ["Flaky Source: could not fetch results."]

    capped_output = crew_tool._run(search_query="fourth query should be skipped")
    assert len(fake_tool.requests) == 3
    assert "limit" in capped_output.lower() or "max" in capped_output.lower()


def test_crewai_trend_researcher_offline_returns_deterministic_preview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _ExplodingSearchTool:
        def search(self, _request: TrendResearchRequest) -> TrendResearchResult:
            raise AssertionError("TrendSearchTool must not be called in offline mode")

    def _forbid_crew(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("ResearcherCrew must not be called in offline mode")

    monkeypatch.setattr(mod, "ResearcherCrew", _forbid_crew)
    researcher = CrewaiTrendResearcher(
        llm=SimpleNamespace(model="offline/stub"),
        search_tool=_ExplodingSearchTool(),
        offline=True,
    )
    request = _sample_request()

    result = researcher.research(request)

    assert result == researcher.research(request)
    assert result.query == "AI coding agents"
    assert len(result.items) >= 1
    combined = " ".join(
        f"{item.title} {item.summary} {item.source_name}" for item in result.items
    )
    assert "AI coding agents" in combined
    assert "TechCrunch" in combined
    assert "Martin Fowler" in combined


def test_crewai_trend_researcher_online_caps_items_and_propagates_tool_warnings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_search = _FakeSearchTool(
        TrendResearchResult(
            query="",
            items=[],
            warnings=["Slow Source: could not fetch results."],
        )
    )
    proposed_items = [
        TrendItem(
            title=f"Trend {idx}",
            url=f"https://techcrunch.com/trend-{idx}",
            summary=f"Summary {idx}",
            source_name="TechCrunch",
        )
        for idx in range(1, 4)
    ]
    captured_inputs: dict[str, Any] = {}

    class _FakeResearcherCrew:
        def __init__(self, _llm: Any, search_tool: CrewaiSearchTool) -> None:
            self._search_tool = search_tool

        def crew(self) -> Any:
            return self

        def kickoff(self, *, inputs: dict[str, Any]) -> Any:
            captured_inputs.update(inputs)
            self._search_tool._run(search_query=inputs["query"])
            return SimpleNamespace(pydantic=TrendResearchOutput(items=proposed_items))

    monkeypatch.setattr(mod, "ResearcherCrew", _FakeResearcherCrew)
    researcher = CrewaiTrendResearcher(
        llm=SimpleNamespace(model="gemini/gemini-3.5-flash-lite"),
        search_tool=fake_search,
    )
    request = _sample_request(max_results=2)

    result = researcher.research(request)

    assert result.query == "AI coding agents"
    assert result.items == proposed_items[:2]
    assert result.warnings == ["Slow Source: could not fetch results."]
    assert captured_inputs["query"] == "AI coding agents"
    assert captured_inputs["max_results"] == 2
    assert captured_inputs["recency_days"] == 14
    assert captured_inputs["sources_summary"] == (
        "TechCrunch [Technology] (techcrunch.com), Martin Fowler (martinfowler.com)"
    )


def test_crewai_trend_researcher_online_translates_llm_errors_and_rejects_missing_pydantic(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _FailingCrew:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def crew(self) -> Any:
            return self

        def kickoff(self, *, inputs: dict[str, Any]) -> Any:
            raise RuntimeError("401 invalid_api_key sk-secret-fragment")

    monkeypatch.setattr(mod, "ResearcherCrew", _FailingCrew)
    researcher = CrewaiTrendResearcher(
        llm=SimpleNamespace(model="openai/gpt-6.2-sol"),
        search_tool=_FakeSearchTool(),
    )

    with (
        caplog.at_level(logging.WARNING, logger=mod.__name__),
        pytest.raises(TrendResearchError) as exc_info,
    ):
        researcher.research(_sample_request())

    assert "Invalid API key for OpenAI (openai/gpt-6.2-sol)" in str(exc_info.value)
    assert "sk-secret-fragment" not in str(exc_info.value)
    assert any(rec.exc_info is not None for rec in caplog.records)

    class _GenericFailingCrew:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def crew(self) -> Any:
            return self

        def kickoff(self, *, inputs: dict[str, Any]) -> Any:
            raise RuntimeError("unexpected upstream failure")

    monkeypatch.setattr(mod, "ResearcherCrew", _GenericFailingCrew)
    with pytest.raises(TrendResearchError) as generic_exc:
        researcher.research(_sample_request())

    assert "Trend research failed" in str(generic_exc.value)
    assert "Draft generation failed" not in str(generic_exc.value)

    class _EmptyPydanticCrew:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def crew(self) -> Any:
            return self

        def kickoff(self, *, inputs: dict[str, Any]) -> Any:
            return SimpleNamespace(pydantic=None, raw="unstructured text")

    monkeypatch.setattr(mod, "ResearcherCrew", _EmptyPydanticCrew)
    with pytest.raises(TrendResearchError):
        researcher.research(_sample_request())


def test_crewai_search_tool_filters_sources_by_name_or_category_with_safe_fallback() -> (
    None
):
    tech = TrendSource(name="Tech.eu", target="tech.eu", category="Technology")
    politics = TrendSource(name="BBC News", target="bbc.com", category="Politics")
    biz = TrendSource(
        name="Euronews", target="euronews.com", category="Business & Finance"
    )
    request = TrendResearchRequest(
        query="AI regulation",
        sources=[tech, politics, biz],
        max_results=3,
        recency_days=14,
    )
    fake_tool = _FakeSearchTool()
    crew_tool = CrewaiSearchTool(search_tool=fake_tool, request=request, max_calls=4)

    crew_tool._run(search_query="coding agents", source_names=["tech.eu"])
    assert [s.name for s in fake_tool.requests[0].sources] == ["Tech.eu"]

    crew_tool._run(search_query="EU AI Act", source_names=["[Politics]", "Euronews"])
    assert [s.name for s in fake_tool.requests[1].sources] == ["BBC News", "Euronews"]

    # Unknown names fall back cleanly to all configured sources.
    crew_tool._run(search_query="broad topic", source_names=["NonExistent"])
    assert [s.name for s in fake_tool.requests[2].sources] == [
        "Tech.eu",
        "BBC News",
        "Euronews",
    ]


def test_crewai_trend_researcher_drops_invalid_urls_before_capping_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    valid_https = TrendItem(
        title="Valid HTTPS",
        url="https://techcrunch.com/valid-1",
        summary="Valid summary 1",
        source_name="TechCrunch",
    )
    valid_http = TrendItem(
        title="Valid HTTP",
        url="http://martinfowler.com/valid-2",
        summary="Valid summary 2",
        source_name="Martin Fowler",
    )
    extra_valid = TrendItem(
        title="Extra Valid",
        url="https://techcrunch.com/valid-3",
        summary="Should be capped",
        source_name="TechCrunch",
    )
    proposed_items = [
        TrendItem(title="Empty", url="", summary="", source_name="TechCrunch"),
        TrendItem(title="Blank", url="   ", summary="", source_name="TechCrunch"),
        TrendItem(
            title="Relative",
            url="martinfowler.com/post",
            summary="",
            source_name="Martin Fowler",
        ),
        TrendItem(
            title="Non-HTTP",
            url="javascript:alert(1)",
            summary="",
            source_name="TechCrunch",
        ),
        valid_https,
        valid_http,
        extra_valid,
    ]

    class _FakeResearcherCrew:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def crew(self) -> Any:
            return self

        def kickoff(self, *, inputs: dict[str, Any]) -> Any:
            return SimpleNamespace(pydantic=TrendResearchOutput(items=proposed_items))

    monkeypatch.setattr(mod, "ResearcherCrew", _FakeResearcherCrew)
    researcher = CrewaiTrendResearcher(
        llm=SimpleNamespace(model="gemini/gemini-3.5-flash-lite"),
        search_tool=_FakeSearchTool(),
    )

    result = researcher.research(_sample_request(max_results=2))

    assert result.items == [valid_https, valid_http]
