from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from linkedin_post_studio.adapters.web_research.ddg_search_tool import (
    DuckDuckGoSearchTool,
)
from linkedin_post_studio.domain.trends import (
    TrendItem,
    TrendResearchRequest,
    TrendSource,
)

_CallRecord = tuple[str, str, str | None, int | None, str | None, str | None]
_Handler = Callable[[str, str | None, int | None], list[dict[str, Any]]]


class _FakeDdgClient:
    def __init__(
        self,
        *,
        news_handler: _Handler | None = None,
        text_handler: _Handler | None = None,
    ) -> None:
        self._news_handler = news_handler or (lambda _q, _tl, _mr: [])
        self._text_handler = text_handler or (lambda _q, _tl, _mr: [])
        self.calls: list[_CallRecord] = []

    def __enter__(self) -> _FakeDdgClient:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def news(
        self,
        query: str,
        *,
        timelimit: str | None = None,
        max_results: int | None = None,
        backend: str | None = None,
        region: str | None = None,
    ) -> list[dict[str, Any]]:
        self.calls.append(("news", query, timelimit, max_results, backend, region))
        return self._news_handler(query, timelimit, max_results)

    def text(
        self,
        query: str,
        *,
        timelimit: str | None = None,
        max_results: int | None = None,
        backend: str | None = None,
        region: str | None = None,
    ) -> list[dict[str, Any]]:
        self.calls.append(("text", query, timelimit, max_results, backend, region))
        return self._text_handler(query, timelimit, max_results)


def test_search_uses_news_primary_and_maps_url_and_published_at() -> None:
    sources = [
        TrendSource(
            name="Euronews", target="euronews.com", category="Business & Finance"
        ),
        TrendSource(name="Tech.eu", target="tech.eu", category="Technology"),
    ]
    responses: dict[str, list[dict[str, Any]]] = {
        "site:euronews.com AI coding agents": [
            {
                "title": "Coding Agents Go Mainstream",
                "url": "https://www.euronews.com/2026/12/09/coding-agents",
                "body": "Adoption surged across engineering teams.",
                "date": "2026-12-09T10:00:00+00:00",
            }
        ],
        "site:tech.eu AI coding agents": [
            {
                "title": "European Agentic Startups",
                "url": "https://tech.eu/2026/12/08/agentic-startups",
                "body": "Practical workflows for reliable agentic coding.",
                "date": "",
            }
        ],
    }
    fake_client = _FakeDdgClient(news_handler=lambda query, _tl, _mr: responses[query])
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
            "news",
            "site:euronews.com AI coding agents",
            "m",
            4,
            "bing,duckduckgo",
            "us-en",
        ),
        (
            "news",
            "site:tech.eu AI coding agents",
            "m",
            4,
            "bing,duckduckgo",
            "us-en",
        ),
    ]
    assert result.query == "AI coding agents"
    assert result.warnings == []
    assert result.items == [
        TrendItem(
            title="Coding Agents Go Mainstream",
            url="https://www.euronews.com/2026/12/09/coding-agents",
            summary="Adoption surged across engineering teams.",
            source_name="Euronews",
            published_at="2026-12-09T10:00:00+00:00",
            category="Business & Finance",
        ),
        TrendItem(
            title="European Agentic Startups",
            url="https://tech.eu/2026/12/08/agentic-startups",
            summary="Practical workflows for reliable agentic coding.",
            source_name="Tech.eu",
            published_at=None,
            category="Technology",
        ),
    ]


def test_search_falls_back_to_text_when_news_returns_no_hits_or_fails() -> None:
    sources = [
        TrendSource(name="Blog A", target="martinfowler.com"),
        TrendSource(name="Blog B", target="simonwillison.net"),
    ]

    def _news_handler(
        query: str, _tl: str | None, _mr: int | None
    ) -> list[dict[str, Any]]:
        if "martinfowler.com" in query:
            raise RuntimeError("No news results")
        return []

    text_responses: dict[str, list[dict[str, Any]]] = {
        "site:martinfowler.com coding agents": [
            {
                "title": "Patterns for Coding Agents",
                "href": "https://martinfowler.com/articles/coding-agents.html",
                "body": "Architecture patterns.",
            }
        ],
        "site:simonwillison.net coding agents": [
            {
                "title": "Agentic Notes",
                "href": "https://simonwillison.net/2026/agentic/",
                "body": "Field notes.",
            }
        ],
    }
    fake_client = _FakeDdgClient(
        news_handler=_news_handler,
        text_handler=lambda query, _tl, _mr: text_responses[query],
    )
    tool = DuckDuckGoSearchTool(client_factory=lambda: fake_client)

    result = tool.search(
        TrendResearchRequest(query="coding agents", sources=sources, max_results=3)
    )

    assert result.warnings == []
    assert [item.url for item in result.items] == [
        "https://martinfowler.com/articles/coding-agents.html",
        "https://simonwillison.net/2026/agentic/",
    ]
    assert fake_client.calls == [
        (
            "news",
            "site:martinfowler.com coding agents",
            "m",
            3,
            "bing,duckduckgo",
            "us-en",
        ),
        (
            "text",
            "site:martinfowler.com coding agents",
            "m",
            3,
            "yahoo,duckduckgo,brave,startpage",
            "us-en",
        ),
        (
            "news",
            "site:simonwillison.net coding agents",
            "m",
            3,
            "bing,duckduckgo",
            "us-en",
        ),
        (
            "text",
            "site:simonwillison.net coding agents",
            "m",
            3,
            "yahoo,duckduckgo,brave,startpage",
            "us-en",
        ),
    ]


@pytest.mark.parametrize(
    ("recency_days", "expected_timelimit"),
    [
        (0, None),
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
    expected_timelimit: str | None,
) -> None:
    fake_client = _FakeDdgClient(
        news_handler=lambda _q, _tl, _mr: [
            {
                "title": "Hit",
                "url": "https://phys.org/news/hit",
                "body": "Summary",
            }
        ]
    )
    tool = DuckDuckGoSearchTool(client_factory=lambda: fake_client)

    request = TrendResearchRequest(
        query="agentic workflows",
        sources=[TrendSource(name="Phys.org", target="phys.org")],
        max_results=3,
        recency_days=recency_days,
    )
    tool.search(request)

    assert fake_client.calls == [
        (
            "news",
            "site:phys.org agentic workflows",
            expected_timelimit,
            3,
            "bing,duckduckgo",
            "us-en",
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
                "url": shared_url,
                "body": "Summary A",
            },
            {
                "title": "Missing URL",
                "body": "Should be skipped",
            },
            {
                "title": "",
                "url": "https://example.com/blank-title",
                "body": "Should be skipped",
            },
        ],
        "site:sub.example.com rag": [
            {
                "title": "Duplicate Copy",
                "url": shared_url,
                "body": "Summary B",
            },
            {
                "url": "https://sub.example.com/no-title",
                "body": "Should be skipped",
            },
            {
                "title": "Unique Post",
                "url": "https://sub.example.com/unique",
                "body": "Summary Unique",
            },
        ],
    }
    fake_client = _FakeDdgClient(news_handler=lambda query, _tl, _mr: responses[query])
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
    ["tech.eu", "https://www.tech.eu/ai/"],
)
def test_search_drops_off_domain_hits_and_keeps_exact_and_subdomains(
    target: str,
) -> None:
    sources = [TrendSource(name="Tech.eu", target=target)]
    hits = [
        {
            "title": "Exact Match",
            "url": "https://tech.eu/exact",
            "body": "On-domain article.",
        },
        {
            "title": "Subdomain Match",
            "url": "https://blog.tech.eu/bar",
            "body": "Subdomain article.",
        },
        {
            "title": "Off-Domain Hit",
            "url": "https://other-site.com/foo",
            "body": "Unrelated host.",
        },
        {
            "title": "Suffix-Spoof Hit",
            "url": "https://nottech.eu/baz",
            "body": "Different root domain.",
        },
    ]
    fake_client = _FakeDdgClient(news_handler=lambda _q, _tl, _mr: hits)
    tool = DuckDuckGoSearchTool(client_factory=lambda: fake_client)

    result = tool.search(TrendResearchRequest(query="ai agents", sources=sources))

    assert [item.url for item in result.items] == [
        "https://tech.eu/exact",
        "https://blog.tech.eu/bar",
    ]


def test_search_filters_non_english_subdomains_paths_and_scripts() -> None:
    sources = [
        TrendSource(name="BBC News", target="bbc.com", category="Politics"),
        TrendSource(name="Euronews", target="euronews.com", category="Business"),
    ]
    responses: dict[str, list[dict[str, Any]]] = {
        "site:bbc.com ai regulation": [
            {
                "title": "EU AI Act Enforcement Begins — Résumé of Rules",
                "url": "https://www.bbc.com/news/articles/eu-ai-act",
                "body": "English article with accented loanword.",
            },
            {
                "title": "BBC Arabic Coverage",
                "url": "https://www.bbc.com/arabic/articles/c12345",
                "body": "Non-English path prefix.",
            },
            {
                "title": "تنظيم الذكاء الاصطناعي في أوروبا",
                "url": "https://www.bbc.com/news/articles/non-latin-title",
                "body": "Arabic script in title.",
            },
        ],
        "site:euronews.com ai regulation": [
            {
                "title": "Arabic Subdomain Article",
                "url": "https://arabic.euronews.com/2026/12/01/ai",
                "body": "Non-English subdomain.",
            },
            {
                "title": "French Subdomain Article",
                "url": "https://fr.euronews.com/2026/12/01/ai",
                "body": "Non-English subdomain.",
            },
            {
                "title": "Europe Sets New AI Guardrails",
                "url": "https://www.euronews.com/next/2026/12/01/ai-guardrails",
                "body": "Valid English article.",
            },
        ],
    }
    fake_client = _FakeDdgClient(news_handler=lambda query, _tl, _mr: responses[query])
    tool = DuckDuckGoSearchTool(client_factory=lambda: fake_client)

    result = tool.search(
        TrendResearchRequest(query="ai regulation", sources=sources, max_results=5)
    )

    assert [item.url for item in result.items] == [
        "https://www.bbc.com/news/articles/eu-ai-act",
        "https://www.euronews.com/next/2026/12/01/ai-guardrails",
    ]


def test_search_warns_and_continues_when_both_backends_raise_for_one_source() -> None:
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
                "url": "https://healthy.example.com/article",
                "body": "Useful trend summary.",
            }
        ]

    fake_client = _FakeDdgClient(news_handler=_handler, text_handler=_handler)
    tool = DuckDuckGoSearchTool(client_factory=lambda: fake_client)

    result = tool.search(TrendResearchRequest(query="llm evals", sources=sources))

    assert len(result.items) == 1
    assert result.items[0].source_name == "Healthy Source"
    assert result.items[0].url == "https://healthy.example.com/article"
    assert len(result.warnings) == 1
    assert "Flaky Source" in result.warnings[0]
    assert "upstream 503 internal trace" not in result.warnings[0]


def test_search_collapses_warnings_when_all_sources_fail() -> None:
    sources = [
        TrendSource(name="Source A", target="a.example.com"),
        TrendSource(name="Source B", target="b.example.com"),
    ]

    def _fail(
        _query: str, _timelimit: str | None, _max_results: int | None
    ) -> list[dict[str, Any]]:
        raise ConnectionError("network is unreachable")

    fake_client = _FakeDdgClient(news_handler=_fail, text_handler=_fail)
    tool = DuckDuckGoSearchTool(client_factory=lambda: fake_client)

    result = tool.search(TrendResearchRequest(query="llm evals", sources=sources))

    assert result.items == []
    assert result.warnings == [
        "Could not fetch results from any selected source. "
        "Check your internet connection and try again."
    ]
