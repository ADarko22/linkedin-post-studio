from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from linkedin_idea_to_post.adapters.web_research.ddg_search_tool import (
    DuckDuckGoSearchTool,
)
from linkedin_idea_to_post.domain.trends import (
    TrendItem,
    TrendResearchRequest,
    TrendSource,
)


class _FakeDdgClient:
    def __init__(
        self,
        handler: Callable[[str, str | None, int | None], list[dict[str, Any]]],
    ) -> None:
        self._handler = handler
        self.calls: list[
            tuple[str, str | None, int | None, str | None, str | None]
        ] = []

    def __enter__(self) -> _FakeDdgClient:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def text(
        self,
        query: str,
        *,
        timelimit: str | None = None,
        max_results: int | None = None,
        backend: str | None = None,
        region: str | None = None,
    ) -> list[dict[str, Any]]:
        self.calls.append((query, timelimit, max_results, backend, region))
        return self._handler(query, timelimit, max_results)


def test_search_scopes_queries_per_source_and_maps_hits_to_trend_items() -> None:
    sources = [
        TrendSource(name="TechCrunch", target="techcrunch.com"),
        TrendSource(name="Martin Fowler", target="martinfowler.com"),
    ]
    responses: dict[str, list[dict[str, Any]]] = {
        "site:techcrunch.com AI coding agents": [
            {
                "title": "Coding Agents Go Mainstream",
                "href": "https://techcrunch.com/coding-agents",
                "body": "Adoption surged across engineering teams.",
            }
        ],
        "site:martinfowler.com AI coding agents": [
            {
                "title": "Patterns for Coding Agents",
                "href": "https://martinfowler.com/articles/coding-agents.html",
                "body": "Practical workflows for reliable agentic coding.",
            }
        ],
    }
    fake_client = _FakeDdgClient(lambda query, _tl, _mr: responses[query])
    tool = DuckDuckGoSearchTool(client_factory=lambda: fake_client)

    request = TrendResearchRequest(
        query="AI coding agents",
        sources=sources,
        max_results=4,
        recency_days=14,
    )
    result = tool.search(request)

    assert fake_client.calls == [
        (
            "site:techcrunch.com AI coding agents",
            "m",
            4,
            "duckduckgo,brave,startpage",
            "wt-wt",
        ),
        (
            "site:martinfowler.com AI coding agents",
            "m",
            4,
            "duckduckgo,brave,startpage",
            "wt-wt",
        ),
    ]
    assert result.query == "AI coding agents"
    assert result.warnings == []
    assert result.items == [
        TrendItem(
            title="Coding Agents Go Mainstream",
            url="https://techcrunch.com/coding-agents",
            summary="Adoption surged across engineering teams.",
            source_name="TechCrunch",
        ),
        TrendItem(
            title="Patterns for Coding Agents",
            url="https://martinfowler.com/articles/coding-agents.html",
            summary="Practical workflows for reliable agentic coding.",
            source_name="Martin Fowler",
        ),
    ]


@pytest.mark.parametrize(
    ("recency_days", "expected_timelimit"),
    [
        (1, "d"),
        (2, "w"),
        (7, "w"),
        (8, "m"),
        (31, "m"),
        (32, "y"),
        (365, "y"),
    ],
)
def test_search_maps_recency_days_to_ddg_timelimit(
    recency_days: int,
    expected_timelimit: str,
) -> None:
    fake_client = _FakeDdgClient(lambda _q, _tl, _mr: [])
    tool = DuckDuckGoSearchTool(client_factory=lambda: fake_client)

    request = TrendResearchRequest(
        query="agentic workflows",
        sources=[TrendSource(name="arXiv", target="arxiv.org")],
        max_results=3,
        recency_days=recency_days,
    )
    tool.search(request)

    assert fake_client.calls == [
        (
            "site:arxiv.org agentic workflows",
            expected_timelimit,
            3,
            "duckduckgo,brave,startpage",
            "wt-wt",
        )
    ]


def test_search_deduplicates_urls_across_sources_and_skips_incomplete_hits() -> None:
    sources = [
        TrendSource(name="Source A", target="example.com"),
        TrendSource(name="Source B", target="sub.example.com"),
    ]
    shared_url = "https://sub.example.com/post"
    responses: dict[str, list[dict[str, Any]]] = {
        "site:example.com rag": [
            {
                "title": "First Copy",
                "href": shared_url,
                "body": "Summary A",
            },
            {
                "title": "Missing URL",
                "body": "Should be skipped",
            },
            {
                "title": "",
                "href": "https://example.com/blank-title",
                "body": "Should be skipped",
            },
        ],
        "site:sub.example.com rag": [
            {
                "title": "Duplicate Copy",
                "href": shared_url,
                "body": "Summary B",
            },
            {
                "href": "https://sub.example.com/no-title",
                "body": "Should be skipped",
            },
            {
                "title": "Unique Post",
                "href": "https://sub.example.com/unique",
                "body": "Summary Unique",
            },
        ],
    }
    fake_client = _FakeDdgClient(lambda query, _tl, _mr: responses[query])
    tool = DuckDuckGoSearchTool(client_factory=lambda: fake_client)

    result = tool.search(TrendResearchRequest(query="rag", sources=sources))

    assert [item.url for item in result.items] == [
        shared_url,
        "https://sub.example.com/unique",
    ]
    assert result.items[0].source_name == "Source A"
    assert result.items[1].source_name == "Source B"


@pytest.mark.parametrize(
    "target",
    ["techcrunch.com", "https://www.techcrunch.com/ai/"],
)
def test_search_drops_off_domain_hits_and_keeps_exact_and_subdomains(
    target: str,
) -> None:
    sources = [TrendSource(name="TechCrunch", target=target)]
    hits = [
        {
            "title": "Exact Match",
            "href": "https://techcrunch.com/exact",
            "body": "On-domain article.",
        },
        {
            "title": "Subdomain Match",
            "href": "https://blog.techcrunch.com/bar",
            "body": "Subdomain article.",
        },
        {
            "title": "Off-Domain Hit",
            "href": "https://other-site.com/foo",
            "body": "Unrelated host.",
        },
        {
            "title": "Suffix-Spoof Hit",
            "href": "https://nottechcrunch.com/baz",
            "body": "Different root domain.",
        },
    ]
    fake_client = _FakeDdgClient(lambda _q, _tl, _mr: hits)
    tool = DuckDuckGoSearchTool(client_factory=lambda: fake_client)

    result = tool.search(TrendResearchRequest(query="ai agents", sources=sources))

    assert [item.url for item in result.items] == [
        "https://techcrunch.com/exact",
        "https://blog.techcrunch.com/bar",
    ]


def test_search_warns_and_continues_when_one_source_raises() -> None:
    sources = [
        TrendSource(name="Flaky Source", target="flaky.example.com"),
        TrendSource(name="Healthy Source", target="healthy.example.com"),
    ]

    def _handler(
        query: str, _timelimit: str | None, _max_results: int | None
    ) -> list[dict[str, Any]]:
        if "flaky.example.com" in query:
            raise RuntimeError("upstream 503 internal trace")
        return [
            {
                "title": "Healthy Result",
                "href": "https://healthy.example.com/article",
                "body": "Useful trend summary.",
            }
        ]

    fake_client = _FakeDdgClient(_handler)
    tool = DuckDuckGoSearchTool(client_factory=lambda: fake_client)

    result = tool.search(TrendResearchRequest(query="llm evals", sources=sources))

    assert len(result.items) == 1
    assert result.items[0].source_name == "Healthy Source"
    assert result.items[0].url == "https://healthy.example.com/article"
    assert len(result.warnings) == 1
    assert "Flaky Source" in result.warnings[0]
    assert "upstream 503 internal trace" not in result.warnings[0]
