# LinkedIn Idea to Post – Web Research

This directory contains web-search tool adapters that implement the domain `TrendSearchTool` protocol for fetching raw
trend items from configured sources.

## Main Components

### 1. [ddg_search_tool.py](ddg_search_tool.py)

`DuckDuckGoSearchTool` implements `TrendSearchTool` using [`ddgs`](https://pypi.org/project/ddgs/) for `web_domain`
sources.

| Method                                                         | Description                                                                                                                                                            |
|----------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `search(request: TrendResearchRequest) -> TrendResearchResult` | Queries each source with `site:<target> <query>` across `backend="duckduckgo,brave,startpage"` and `region="wt-wt"`, filters off-domain hits, deduplicates by URL, and returns items plus any warnings. |

An optional `client_factory` constructor argument (defaulting to `DDGS`) allows injecting a fake client in unit tests
without live network calls.

#### Search Backends, Region, & Hostname Verification

- **Pinned Backends (`backend="duckduckgo,brave,startpage"`)**: `ddgs` v9's default `backend="auto"` prioritizes
  encyclopedia backends (`wikipedia`, `grokipedia`) and shuffles lower-precision engines that often ignore `site:`
  operators. Locking to `duckduckgo,brave,startpage` keeps keyless web search focused on general web engines that
  support domain scoping.
- **Global Region (`region="wt-wt"`)**: Avoids US-biased defaults so European and international publications return
  consistent results.
- **Hostname Verification (`_matches_domain`)**: Drops off-domain results whose parsed URL hostname does not match the
  configured source domain (exact match or subdomain, normalizing leading `www.`).

#### Recency Mapping (`recency_days` -> `timelimit`)

DuckDuckGo's `timelimit` parameter uses coarse buckets, mapped from `request.recency_days` by `_timelimit_for`:

| `recency_days` | DuckDuckGo `timelimit` | Meaning    |
|----------------|------------------------|------------|
| `<= 1`         | `"d"`                  | Past day   |
| `2–7`          | `"w"`                  | Past week  |
| `8–31`         | `"m"`                  | Past month |
| `> 31`         | `"y"`                  | Past year  |

#### URL Deduplication & Generic Warnings

- **Deduplication**: Tracks `seen_urls` across all sources in a single `search()` call and skips hits with missing
  `title`, missing `href`, or a previously seen URL.
- **Per-Source Fault Isolation**: Each source query is wrapped in `try ... except Exception`. On failure, the full
  exception is logged internally and a plain warning (`"<source.name>: could not fetch results."`) is appended to
  `TrendResearchResult.warnings` so remaining sources still complete normally.

## Swapping Search Tool Adapters

Because the researcher depends only on the `TrendSearchTool` protocol (`search(request: TrendResearchRequest) -> TrendResearchResult`),
you can swap in another search provider (such as [Tavily](https://docs.tavily.com/), [Brave Search API](https://brave.com/search/api/),
or a future RSS/API adapter) by implementing `TrendSearchTool` and wiring it into `CrewaiTrendResearcher` in
[app_context.py](../../app_context.py).

### External Boundaries

1. [TrendSearchTool](../../domain/trends.py) (from domain): the contract implemented by web search adapters.
2. [TrendResearchRequest](../../domain/trends.py), [TrendResearchResult](../../domain/trends.py), and
   [TrendItem](../../domain/trends.py) (from domain): input and output models crossing the adapter boundary.
3. [**`ddgs`**](https://pypi.org/project/ddgs/): third-party DuckDuckGo search client used by `DuckDuckGoSearchTool`.
