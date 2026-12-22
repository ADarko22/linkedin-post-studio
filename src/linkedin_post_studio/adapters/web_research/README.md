# LinkedIn Post Studio – Web Research

This directory contains web-search tool adapters that implement the domain `TrendSearchTool` protocol for fetching raw
trend items from configured sources.

## Main Components

### 1. [ddg_search_tool.py](ddg_search_tool.py)

`DuckDuckGoSearchTool` implements `TrendSearchTool` using [`ddgs`](https://pypi.org/project/ddgs/) for `web_domain`
sources.

| Method                                                         | Description                                                                                                                                                            |
|----------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `search(request: TrendResearchRequest) -> TrendResearchResult` | Queries each source with `site:<target> <query>` using `ddgs.news` (`backend="bing,duckduckgo"`, `region="us-en"`) first, falling back to `ddgs.text` (`backend="yahoo,duckduckgo,brave,startpage"`, `region="us-en"`) when no on-domain English news hits are returned; populates `published_at` and `category`, deduplicates by URL, and collects warnings. |

An optional `client_factory` constructor argument (defaulting to `DDGS`) allows injecting a fake client in unit tests
without live network calls.

#### Search Backends, Fallback, English Filter & Hostname Verification

- **News-First with Text Fallback**: `ddgs.news` (`backend="bing,duckduckgo"`) reliably returns fresh, dated
  (`date` → `TrendItem.published_at`) articles for `site:<domain>` queries across news publications. When `news()`
  returns no qualifying hits or fails (for example on personal blogs or non-news sites), `_search_source` falls back
  once to `ddgs.text` (`backend="yahoo,duckduckgo,brave,startpage"`), normalizing both `url` (news) and `href` (text).
- **English-First Region (`region="us-en"`) & Language Guard (`_is_english_hit`)**: Requests English-language results
  from DuckDuckGo and filters out non-English hits by rejecting:
  - non-English subdomains from [`resources/lexicons/non_english_subdomains.txt`](../../resources/lexicons/non_english_subdomains.txt),
  - non-English leading URL path prefixes from [`resources/lexicons/non_english_path_prefixes.txt`](../../resources/lexicons/non_english_path_prefixes.txt),
  - titles containing non-Latin scripts (Cyrillic, Hebrew, Arabic, Devanagari, CJK/Kana/Hangul).
- **Hostname Verification (`_matches_domain`)**: Drops off-domain results whose parsed URL hostname does not match the
  configured source domain (exact match or subdomain, normalizing leading `www.`). Each accepted `TrendItem` also
  inherits `category = source.category.strip()`.

#### Recency Mapping (`recency_days` -> `timelimit`)

DuckDuckGo's `timelimit` parameter uses coarse buckets, mapped from `request.recency_days` by `_timelimit_for`:

| `recency_days` | DuckDuckGo `timelimit` | Meaning                     |
|----------------|------------------------|-----------------------------|
| `<= 0`         | `None`                 | Any time (no date filter)   |
| `1`            | `"d"`                  | Past day                    |
| `2–7`          | `"w"`                  | Past week                   |
| `8–31`         | `"m"`                  | Past month                  |
| `> 31`         | `"y"`                  | Past year                   |

#### URL Deduplication & Generic Warnings

- **Deduplication**: Tracks `seen_urls` across all sources in a single `search()` call and skips hits with missing
  `title`, missing `url`/`href`, an off-domain host, a non-English URL/title, or a previously seen URL.
- **Per-Source Fault Isolation**: Each backend attempt is wrapped in a single generic `try ... except Exception`. If
  `news()` fails, the fallback `text()` attempt still runs cleanly; only if both attempts fail is a plain warning
  (`"<source.name>: could not fetch results."`) appended to `TrendResearchResult.warnings` so remaining sources still
  complete normally. If **all** selected sources fail, per-source warnings collapse into a single connectivity message.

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
