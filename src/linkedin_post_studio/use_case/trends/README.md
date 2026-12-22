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
    participant GNews as Google News RSS
    Note over User, GNews: Research Trends Operation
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
        loop For each domain batch (up to 6 domains)
            Tool ->> GNews: RSS "(site:d1 OR site:d2 ...) <query> when:<N>d"
            activate GNews
            GNews -->> Tool: Google-ranked dated XML items
            deactivate GNews
        end
        Note over Tool: Filter English, map sources, cap hits (recency retry if 0)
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
| `research_groups(groups: Sequence[tuple[str, str]], *, full_query: str, max_results: int \| None = None, recency_days: int \| None = None, cancel_event: Event \| None = None, partial_items: dict[str, TrendItem] \| None = None, on_progress: Callable[[str], None] \| None = None) -> TrendResearchResult` | Validates all `(category, query)` groups up front (failing fast before any search call), executes each group against its matching sources with optional cooperative cancellation, live stage progress callbacks, and streaming partial results, deduplicates URLs and warnings, and ranks the combined items once against `full_query`. |

> **Result Deduplication & Best Usage:** Both `research_groups` (within a single run) and the GUI's `DraftContextState.merge_trend_results` (across multiple runs in a draft session) deduplicate trend briefs by their primary article URL (case-insensitive). Re-running the exact same topics, area, and freshness window generally hits the same ~10–20 RSS articles and may add few or zero new cards (the GUI reports exact *added* vs *already listed* counts). To explore fresh angles, refine or add a topic keyword, target a specific **Area** on a topic pill, or widen the **Freshness** window.

### Semantic Keyword Extraction ([keyword_extractor.py](keyword_extractor.py))

Long ideas or multi-sentence drafts make poor literal search queries. `keyword_extractor.py` implements lightweight,
local [KeyBERT](https://maartengr.github.io/KeyBERT/)-style keyword extraction (zero LLM calls) and builds targeted
`OR`-joined topic queries:

| Function                                                                                                            | Description                                                                                                                                                                                                                                   |
|---------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `needs_keyword_extraction(text: str) -> bool`                                                                       | Returns `True` when sanitized text is multi-sentence, multi-line, or longer than 8 words; concise single-sentence topics bypass embedding overhead.                                                                                           |
| `extract_trend_keywords(text: str, embedding_generator: EmbeddingGenerator, *, max_keywords: int = 4) -> list[str]` | Passes short single-sentence topics straight through. For longer inputs, extracts `#hashtags` and 1–2 word phrases (capped at 150 candidates, prioritizing `#hashtags`, with stopwords from [`resources/lexicons/stopwords_en.txt`](../../resources/lexicons/stopwords_en.txt)), batch-embeds the document and candidates via `EmbeddingGenerator.embed_texts`, ranks by [Cosine Similarity](https://en.wikipedia.org/wiki/Cosine_similarity), and suppresses token-overlapping phrases. |
| `build_search_query(keywords: Sequence[str]) -> str`                                                                | Deduplicates keywords case-insensitively and joins 2+ keywords with unquoted `" OR "` (e.g. `coding agents OR context engineering OR evals`) to preserve recall across scraped search engines. The CrewAI researcher prompt further instructs the agent to pass 1 focused 2–4 word topic per `search_trend_sources` call. |

### Semantic Relevance Ranking ([ranking.py](ranking.py))

Search engines return raw hits in inconsistent order across multiple sources and queries. Because ranking lives in the
use-case layer rather than inside a single search adapter, it works identically for `GoogleNewsRssSearchTool` and any
future search backend.

| Function                                                                                                                 | Description                                                                                                                                                                                 |
|--------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `rank_trends_by_relevance(items: Sequence[TrendItem], query: str, embedding_generator: EmbeddingGenerator) -> list[TrendItem]` | Batch-embeds `query` and each trend brief's `title`, `summary`, and `details` in one `embed_texts` call and returns items ordered by descending [Cosine Similarity](https://en.wikipedia.org/wiki/Cosine_similarity) (preserving input order on ties). |

### Curated Area-Labeled Sources

Each `TrendSource` in `[[trends.sources]]` defines a trusted publication/domain (`name`, `target`, `category`, `kind`,
`enabled`) across curated macro-areas (`Business & Finance`, `Technology`, `Politics`, `Science`, `Sports`,
`Culture & Lifestyle`, plus any custom area). All **15** default English-first presets are free (no paywall) and
live-verified on Google News RSS:
- **Enabled by default (6):** `CNBC`, `Ars Technica`, `TechCrunch`, `The New Stack`, `Politico Europe`, `The Guardian`.
- **Toggleable presets (9):** `AP News`, `EU-Startups`, `VentureBeat`, `Tech.eu`, `BBC News`, `Phys.org`, `ScienceDaily`, `ESPN`, `NPR`.

Custom sources added by the user persist in `config.toml` until changed.

## Types of Trend Search

| Search Type | Status | What It Does | User Interaction |
|---|---|---|---|
| **Web Domain Search (`web_domain`)** | **Implemented** | Searches your configured publications (`[[trends.sources]]`) via keyless, pure-stdlib **Google News RSS** (`en-US`, domain-OR batching, bounded hit cap, automatic recency-relaxation fallback, English-only filter) so the AI Researcher can synthesize grounded Trend Briefs. | On-demand: enter an idea or topic chips and click **Research**. |
| **RSS & Atom Feeds (`rss_feed`)** | **Planned** | Polls publication feeds directly to surface fresh stories by category without requiring a search query. | Proactive: browse clickable "Trending Now" chips by area and attach them as draft context. |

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
    - [GoogleNewsRssSearchTool](../../adapters/web_research/google_news_rss_tool.py) (from `web_research`): the
      keyless, pure-stdlib `web_domain` implementation backed by Google News RSS.
4. [EmbeddingGenerator](../../domain/embedding.py) (from domain): provides batched `embed_texts` embeddings used by
   [keyword_extractor.py](keyword_extractor.py) for semantic candidate ranking and by [ranking.py](ranking.py) for
   engine-agnostic trend relevance ranking.
    - [PyTorchEmbeddingGenerator](../../adapters/embedding/embedding_generator.py) (from `embedding`): local sentence-transformers implementation.
