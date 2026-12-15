# LinkedIn Idea to Post – Trends Research

This directory contains the orchestration logic for researching timely, high-signal industry trends across configured
sources for a given topic.

The main class is [TrendResearchService](trend_research_service.py), which validates the query, selects the active
`TrendSource` entries from `TrendsSettingsProtocol`, builds a `TrendResearchRequest`, and delegates execution to a
`TrendResearcher` implementation.

## Trend Research Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Service as TrendResearchService
    participant Researcher as TrendResearcher
    participant Bridge as CrewaiSearchTool
    participant Tool as TrendSearchTool
    participant DDG as DuckDuckGo
    Note over User, DDG: Research Trends Operation
    User ->> Service: research(query, source_names, max_results, recency_days)
    activate Service
    Note over Service: Validate query & resolve enabled/named sources
    Service ->> Researcher: research(TrendResearchRequest)
    activate Researcher
    loop Up to max search calls (default 3)
        Researcher ->> Bridge: search_trend_sources(search_query)
        activate Bridge
        Bridge ->> Tool: search(TrendResearchRequest)
        activate Tool
        loop For each selected TrendSource
            Tool ->> DDG: text("site:<domain> <query>", timelimit, max_results)
            activate DDG
            DDG -->> Tool: search hits (or error -> warning)
            deactivate DDG
        end
        Note over Tool: Deduplicate hits by URL
        Tool -->> Bridge: TrendResearchResult
        deactivate Tool
        Bridge -->> Researcher: formatted hits (collects warnings)
        deactivate Bridge
    end
    Note over Researcher: Curate grounded TrendItems (exact tool URLs)
    Researcher -->> Service: TrendResearchResult
    deactivate Researcher
    Service -->> User: TrendResearchResult
    deactivate Service
```

## Main Components

### The [TrendResearchService](trend_research_service.py)

`TrendResearchService` coordinates trend research while remaining decoupled from `config.py` through
`TrendsSettingsProtocol` (`max_results`, `recency_days`, `sources`).

| Method                                                                                                                    | Description                                                                                                                                                                             |
|---------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `research(query: str, *, source_names: Sequence[str] \| None = None, max_results: int \| None = None, recency_days: int \| None = None) -> TrendResearchResult` | Trims and validates `query`, resolves enabled sources (or explicit case-insensitive `source_names`), applies settings defaults, and delegates to `TrendResearcher.research(request)`. |

## Types of Trend Search

Trend sources are modeled cleanly via `TrendSourceKind` so new source types can be added incrementally without changing
the core research workflow.

### Implemented

- **Web Domain Search (`web_domain`)**: Queries each configured domain using the `site:<domain> <query>` search operator
  and a recency time window (`d`, `w`, `m`, `y`) via keyless DuckDuckGo text search (`ddgs`).
  - Learn more: [DuckDuckGo Search Syntax](https://duckduckgo.com/duckduckgo-help-pages/results/syntax/),
    [`ddgs` on PyPI](https://pypi.org/project/ddgs/).

### Planned Source Types

The source types below are **planned for future incremental iterations** (not yet implemented):

| Source Type                                           | How It Will Work                                                                      | Learning Resources                                                                                                                                                                        |
|-------------------------------------------------------|---------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **RSS & Atom Feeds**                                  | Poll publication syndication feeds directly for fresh articles without search latency | [RSS 2.0 Specification](https://www.rssboard.org/rss-specification), [Atom Syndication Format (RFC 4287)](https://datatracker.ietf.org/doc/html/rfc4287), [`feedparser` Docs](https://feedparser.readthedocs.io/) |
| **Hacker News API**                                   | Dedicated Algolia API adapter with points/comment ranking (`news.ycombinator.com` is currently searched only via generic `web_domain`) | [Hacker News Search API (Algolia)](https://hn.algolia.com/api)                                                                                                                            |
| **Reddit Subreddits**                                 | Pull topical community threads from curated subreddits via feed endpoints             | [Reddit RSS Feeds Guide](https://www.reddit.com/wiki/rss/)                                                                                                                                |
| **Dedicated Search API Providers (`TrendSearchTool`)** | Swap `DuckDuckGoSearchTool` for an API-backed search adapter implementing `TrendSearchTool` | [Tavily Search API](https://docs.tavily.com/), [Brave Search API](https://brave.com/search/api/)                                                                                          |

### Integrations

#### Implemented

- **Standalone CLI (`li2p research`)**: Runs trend research directly for a topic with optional `--source`,
  `--max-results`, `--recency-days`, and `--offline` flags.
- **Drafting integration (`li2p draft --trends`)**: Attaches researched `TrendItem` results to
  `DraftContext.trend_items` and injects them into `WriterCrew` prompts via `<trend_context>` (requiring exact raw URL
  citations whenever a trend is referenced).
- **GUI integration (`li2p-gui`)**: Dedicated **AI Researcher** and **Trends** (editable `[[trends.sources]]`) cards in
  the **Config** tab and an interactive **Trends Research** pane in Draft Context Studio (direct Research from the
  current Idea, unchecked proposals by default, `V · K · T` context chip, and Draft History restore).

### External Boundaries

1. [TrendSource](../../domain/trends.py), [TrendItem](../../domain/trends.py),
   [TrendResearchRequest](../../domain/trends.py), [TrendResearchResult](../../domain/trends.py), and
   [TrendResearchError](../../domain/trends.py) (from domain): core models and error type defining the trend research
   boundary.
2. [TrendResearcher](../../domain/trends.py) (from domain): the agent protocol for researching a topic and proposing
   curated `TrendItem` results.
    - [CrewaiTrendResearcher](../../adapters/ai_workflow/crewai_trend_researcher.py) (from `ai_workflow`): the CrewAI
      implementation of the `TrendResearcher` contract.
3. [TrendSearchTool](../../domain/trends.py) (from domain): the tool protocol used to fetch raw `TrendItem` candidates
   from configured sources.
    - [DuckDuckGoSearchTool](../../adapters/web_research/ddg_search_tool.py) (from `web_research`): the `web_domain`
      implementation backed by `ddgs`.
