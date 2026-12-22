from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

from linkedin_post_studio.adapters.web_research.google_news_rss_tool import (
    GoogleNewsRssSearchTool,
)
from linkedin_post_studio.domain.trends import TrendResearchRequest, TrendSource


def _rss_xml(*items: tuple[str, str, str, str, str]) -> str:
    """Build a minimal Google News RSS XML document.

    Each item tuple is (title, link, pub_date, source_name, source_url).
    """
    blocks: list[str] = []
    for title, link, pub_date, source_name, source_url in items:
        blocks.append(
            "<item>"
            f"<title>{title}</title>"
            f"<link>{link}</link>"
            f"<pubDate>{pub_date}</pubDate>"
            f'<source url="{source_url}">{source_name}</source>'
            "</item>"
        )
    return f"<rss version='2.0'><channel>{''.join(blocks)}</channel></rss>"


def test_google_news_search_builds_regional_domain_query_and_parses_hits() -> None:
    sources = [
        TrendSource(name="TechCrunch", target="techcrunch.com", category="Technology"),
        TrendSource(
            name="The New Stack", target="thenewstack.io", category="Technology"
        ),
    ]
    seen_urls: list[str] = []

    def fake_fetch(url: str) -> str:
        seen_urls.append(url)
        return _rss_xml(
            (
                "AI Agents Ship Faster - TechCrunch",
                "https://news.google.com/rss/articles/tc-1",
                "Mon, 21 Dec 2026 10:30:00 GMT",
                "TechCrunch",
                "https://techcrunch.com",
            ),
            (
                "Coding Agents Benchmarks - The New Stack",
                "https://news.google.com/rss/articles/tns-1",
                "Sun, 20 Dec 2026 08:00:00 GMT",
                "The New Stack",
                "https://thenewstack.io",
            ),
            (
                "Unmatched Off-Domain Hit - Random Blog",
                "https://news.google.com/rss/articles/off-1",
                "Sun, 20 Dec 2026 08:00:00 GMT",
                "Random Blog",
                "https://randomblog.example",
            ),
        )

    tool = GoogleNewsRssSearchTool(fetch_xml=fake_fetch)
    result = tool.search(
        TrendResearchRequest(
            query="AI coding agents",
            sources=sources,
            max_results=5,
            recency_days=30,
        )
    )

    assert len(seen_urls) == 1
    params = parse_qs(urlsplit(seen_urls[0]).query)
    assert params["hl"] == ["en-US"]
    assert params["gl"] == ["US"]
    assert params["ceid"] == ["US:en"]
    q = params["q"][0]
    assert "site:techcrunch.com" in q
    assert "site:thenewstack.io" in q
    assert "AI coding agents" in q
    assert "when:30d" in q

    assert result.warnings == []
    assert [
        (i.title, i.source_name, i.category, i.published_at) for i in result.items
    ] == [
        ("AI Agents Ship Faster", "TechCrunch", "Technology", "2026-12-21"),
        ("Coding Agents Benchmarks", "The New Stack", "Technology", "2026-12-20"),
    ]


def test_google_news_search_relaxes_recency_once_when_window_has_no_hits() -> None:
    sources = [TrendSource(name="CNBC", target="cnbc.com", category="Business")]
    queries: list[str] = []

    def fake_fetch(url: str) -> str:
        q = parse_qs(urlsplit(url).query)["q"][0]
        queries.append(q)
        if "when:7d" in q:
            return _rss_xml()
        return _rss_xml(
            (
                "Older Business Shift - CNBC",
                "https://news.google.com/rss/articles/cnbc-1",
                "Fri, 01 Nov 2026 12:00:00 GMT",
                "CNBC",
                "https://www.cnbc.com",
            )
        )

    tool = GoogleNewsRssSearchTool(fetch_xml=fake_fetch)
    result = tool.search(
        TrendResearchRequest(
            query="enterprise AI",
            sources=sources,
            max_results=5,
            recency_days=7,
        )
    )

    assert len(queries) == 2
    assert "when:7d" in queries[0]
    assert "when:" not in queries[1]
    assert len(result.items) == 1
    assert result.items[0].title == "Older Business Shift"
    assert any("broadened to any time" in w for w in result.warnings)


def test_google_news_search_batches_domains_filters_non_english_and_caps_hits() -> None:
    sources = [
        TrendSource(name=f"Source {i}", target=f"s{i}.example.com", category="Tech")
        for i in range(8)
    ]
    fetched: list[str] = []

    def fake_fetch(url: str) -> str:
        fetched.append(url)
        batch_num = len(fetched)
        source_idx = 0 if batch_num == 1 else 6
        count = 6 if batch_num == 1 else 8
        entries = [
            (
                "Arabic Title - Source 0",
                "https://news.google.com/rss/articles/ar-1",
                "Mon, 21 Dec 2026 10:00:00 GMT",
                "Source 0",
                "https://arabic.s0.example.com",
            ),
            (
                "تنظيم الذكاء الاصطناعي - Source 0",
                "https://news.google.com/rss/articles/ar-2",
                "Mon, 21 Dec 2026 10:00:00 GMT",
                "Source 0",
                "https://s0.example.com",
            ),
        ]
        for k in range(count):
            entries.append(
                (
                    f"Valid Story {batch_num}-{k} - Source {source_idx}",
                    f"https://news.google.com/rss/articles/ok-{batch_num}-{k}",
                    "Mon, 21 Dec 2026 10:00:00 GMT",
                    f"Source {source_idx}",
                    f"https://s{source_idx}.example.com",
                )
            )
        return _rss_xml(*entries)

    tool = GoogleNewsRssSearchTool(fetch_xml=fake_fetch)
    result = tool.search(
        TrendResearchRequest(
            query="AI",
            sources=sources,
            max_results=5,
            recency_days=0,
        )
    )

    # 8 sources chunked into 2 batches (6 + 2), total hits capped cleanly.
    assert len(fetched) == 2
    assert len(result.items) == 10
    assert all("Arabic" not in i.title for i in result.items)


def test_google_news_search_returns_clear_warning_when_all_batches_fail() -> None:
    sources = [TrendSource(name="CNBC", target="cnbc.com")]

    def fail_fetch(_url: str) -> str:
        raise OSError("network unreachable")

    tool = GoogleNewsRssSearchTool(fetch_xml=fail_fetch)
    result = tool.search(TrendResearchRequest(query="AI", sources=sources))

    assert result.items == []
    assert result.warnings == [
        "Could not fetch results from Google News. "
        "Check your internet connection and try again."
    ]
