# LinkedIn Post Studio – Trends Research

This directory contains the orchestration logic for researching timely, high-signal industry trends across configured
sources for a given topic.

The main class is [TrendResearchService](trend_research_service.py), which validates the query, selects the active
`TrendSource` entries from `TrendsSettingsProtocol`, builds a `TrendResearchRequest`, delegates execution to a
`TrendResearcher` implementation, and ranks returned items by semantic relevance to the query.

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
    User ->> Service: research(query, source_names, categories, max_results, recency_days)
    activate Service
    Note over Service: Validate query & resolve enabled/named/area-filtered sources
    Service ->> Researcher: research(TrendResearchRequest)
    activate Researcher
    loop Up to max search calls (default 3)
        Researcher ->> Bridge: search_trend_sources(search_query, source_names)
        activate Bridge
        Note over Bridge: Narrow to topic-matching sources (name/area)
        Bridge ->> Tool: search(TrendResearchRequest)
        activate Tool
        loop For each selected TrendSource
            Tool ->> DDG: news("site:<domain> <query>", timelimit, max_results) -> fallback text(...)
            activate DDG
            DDG -->> Tool: dated search hits (or error -> warning)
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
    Note over Service: Rank items by semantic relevance (ranking.py)
    Service -->> User: TrendResearchResult
    deactivate Service
```

## Main Components

### The [TrendResearchService](trend_research_service.py)

`TrendResearchService` coordinates trend research while remaining decoupled from `config.py` through
`TrendsSettingsProtocol` (`max_results`, `recency_days`, `sources`).

| Method                                                                                                                                                                          | Description                                                                                                                                                                                                                   |
|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `research(query: str, *, source_names: Sequence[str] \| None = None, categories: Sequence[str] \| None = None, max_results: int \| None = None, recency_days: int \| None = None) -> TrendResearchResult` | Trims and validates `query`, resolves enabled or named sources, optionally intersects them with case-insensitive `categories` (areas), delegates to `TrendResearcher.research(request)`, and ranks items semantically. |
| `research_groups(groups: Sequence[tuple[str, str]], *, full_query: str, max_results: int \| None = None, recency_days: int \| None = None, cancel_event: Event \| None = None, partial_items: dict[str, TrendItem] \| None = None) -> TrendResearchResult` | Validates all `(category, query)` groups up front (failing fast before any search call), executes each group against its matching sources with optional cooperative cancellation and streaming partial results, deduplicates URLs and warnings, and ranks the combined items once against `full_query`. |

### Semantic Keyword Extraction ([keyword_extractor.py](keyword_extractor.py))

Long ideas or multi-sentence drafts make poor literal search queries. `keyword_extractor.py` implements lightweight,
local [KeyBERT](https://maartengr.github.io/KeyBERT/)-style keyword extraction (zero LLM calls) and builds targeted
[DuckDuckGo Search Syntax](https://duckduckgo.com/duckduckgo-help-pages/results/syntax/) queries:

| Function                                                                                                            | Description                                                                                                                                                                                                                                   |
|---------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `needs_keyword_extraction(text: str) -> bool`                                                                       | Returns `True` when sanitized text is multi-sentence, multi-line, or longer than 8 words; concise single-sentence topics bypass embedding overhead.                                                                                           |
| `extract_trend_keywords(text: str, embedding_generator: EmbeddingGenerator, *, max_keywords: int = 4) -> list[str]` | Passes short single-sentence topics straight through. For longer inputs, extracts `#hashtags` and 1–2 word phrases (capped at 150 candidates, prioritizing `#hashtags`, with stopwords from [`resources/lexicons/stopwords_en.txt`](../../resources/lexicons/stopwords_en.txt)), batch-embeds the document and candidates via `EmbeddingGenerator.embed_texts`, ranks by [Cosine Similarity](https://en.wikipedia.org/wiki/Cosine_similarity), and suppresses token-overlapping phrases. |
| `build_search_query(keywords: Sequence[str]) -> str`                                                                | Deduplicates keywords case-insensitively and joins 2+ keywords with unquoted `" OR "` (e.g. `coding agents OR context engineering OR evals`) to preserve recall across scraped search engines. The CrewAI researcher prompt further instructs the agent to pass 1 focused 2–4 word topic per `search_trend_sources` call. |

### Semantic Relevance Ranking ([ranking.py](ranking.py))

Search engines return raw hits in inconsistent order across multiple sources and queries. Because ranking lives in the
use-case layer rather than inside a single search adapter, it works identically for `DuckDuckGoSearchTool` and any
future search backend (RSS, Algolia, Brave API, Tavily).

| Function                                                                                                                 | Description                                                                                                                                                                                 |
|--------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `rank_trends_by_relevance(items: Sequence[TrendItem], query: str, embedding_generator: EmbeddingGenerator) -> list[TrendItem]` | Batch-embeds `query` and each trend brief's `title`, `summary`, and `details` in one `embed_texts` call and returns items ordered by descending [Cosine Similarity](https://en.wikipedia.org/wiki/Cosine_similarity) (preserving input order on ties). |

### Curated Area-Labeled Sources

Each `TrendSource` includes an optional `category` label (curated macro-areas in `config.py`: `Business & Finance`,
`Technology`, `Politics`, `Science`, `Sports`, `Culture & Lifestyle`, plus any user-defined area). All **13** default
English-first presets are free (no paywall) and live-verified via `ddgs.news`:
- **Enabled by default (5):** `CNBC`, `Ars Technica`, `TechCrunch`, `Politico Europe`, `The Guardian`.
- **Toggleable presets (8):** `AP News`, `EU-Startups`, `Tech.eu`, `BBC News`, `Phys.org`, `ScienceDaily`, `ESPN`, `NPR`.

Custom sources added by the user persist in `config.toml` until changed.

## Types of Trend Search

Trend sources are modeled cleanly via `TrendSourceKind` so new source types can be added incrementally without changing
the core research workflow.

### Implemented

- **Web Domain Search (`web_domain`)**: Queries each configured domain using the `site:<domain> <query>` search operator
  and an optional recency time window (`d`, `w`, `m`, `y`, or `None` when `recency_days=0` for any time) via keyless
  `ddgs.news` (`backend="bing,duckduckgo"`, `region="us-en"`) with `ddgs.text`
  (`backend="yahoo,duckduckgo,brave,startpage"`) fallback, hostname verification, and English-only filtering (rejecting
  non-English subdomains/path prefixes from `resources/lexicons/` and non-Latin script titles).
  - Learn more: [DuckDuckGo Search Syntax](https://duckduckgo.com/duckduckgo-help-pages/results/syntax/),
    [`ddgs` on PyPI](https://pypi.org/project/ddgs/).

### Planned Source Types

The source types below are **planned for future incremental iterations** (not yet implemented):

| Source Type                                           | How It Will Work                                                                      | Learning Resources                                                                                                                                                                        |
|-------------------------------------------------------|---------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **RSS & Atom Feeds**                                  | Poll publication syndication feeds directly for fresh articles without search latency | [RSS 2.0 Specification](https://www.rssboard.org/rss-specification), [Atom Syndication Format (RFC 4287)](https://datatracker.ietf.org/doc/html/rfc4287), [`feedparser` Docs](https://feedparser.readthedocs.io/) |
| **Hacker News API**                                   | Dedicated Algolia API adapter with points/comment ranking                             | [Hacker News Search API (Algolia)](https://hn.algolia.com/api)                                                                                                                            |
| **Reddit Subreddits**                                 | Pull topical community threads from curated subreddits via feed endpoints             | [Reddit RSS Feeds Guide](https://www.reddit.com/wiki/rss/)                                                                                                                                |
| **Dedicated Search API Providers (`TrendSearchTool`)** | Swap `DuckDuckGoSearchTool` for an API-backed search adapter implementing `TrendSearchTool` | [Tavily Search API](https://docs.tavily.com/), [Brave Search API](https://brave.com/search/api/)                                                                                          |

### Integrations

#### Implemented

- **Standalone CLI (`lips research`)**: Runs trend research directly for a topic with optional `--source`,
  `--max-results`, `--recency-days`, and `--offline` flags.
- **Drafting integration (`lips draft --trends`)**: Attaches researched `TrendItem` results to
  `DraftContext.trend_items` and injects them into `WriterCrew` prompts via `<trend_context>` (requiring exact raw URL
  citations whenever a trend is referenced).
- **GUI integration (`lips-gui`)**: Dedicated **AI Researcher** and **Trends** (editable `[[trends.sources]]`) cards in
  the **Config** tab and an interactive **Trends Research** pane in Draft Context Studio (removable semantic keyword
  chips auto-extracted from the Idea, unchecked proposals by default, `V · K · T` context chip, and Draft History
  restore).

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
4. [EmbeddingGenerator](../../domain/embedding.py) (from domain): provides batched `embed_texts` embeddings used by
   [keyword_extractor.py](keyword_extractor.py) for semantic candidate ranking and by [ranking.py](ranking.py) for
   engine-agnostic trend relevance ranking.
    - [PyTorchEmbeddingGenerator](../../adapters/embedding/embedding_generator.py) (from `embedding`): local sentence-transformers implementation.
