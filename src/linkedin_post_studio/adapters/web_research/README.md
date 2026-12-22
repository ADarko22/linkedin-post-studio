# LinkedIn Post Studio – Web Research

This directory contains web-search tool adapters implementing the domain `TrendSearchTool` protocol for fetching grounded
articles from configured publications.

## Main Component

### [google_news_rss_tool.py](google_news_rss_tool.py)

`GoogleNewsRssSearchTool` implements `TrendSearchTool` using **100% Python stdlib** (`urllib.request`, `urllib.parse`,
`xml.etree.ElementTree`, `email.utils.parsedate_to_datetime`) against Google News RSS Search
(`https://news.google.com/rss/search`)—zero extra dependencies and zero API keys.

| Method | Description |
|---|---|
| `search(request: TrendResearchRequest) -> TrendResearchResult` | Batches configured `web_domain` sources into domain-scoped Google News RSS queries, parses dated English hits, maps each `<source url>` back to the configured `TrendSource`, caps returned hits, relaxes recency once on empty results, and collects clean user-facing warnings. |

An optional `fetch_xml` constructor argument (defaulting to `_default_fetch_xml` with an 8s timeout) allows injecting
mock XML responses in unit tests without live network calls.

#### Query Strategy, Regional Parameters & Bounds

- **Regional Parameters (`_DEFAULT_LOCALE`):** Queries pass `hl=en-US&gl=US&ceid=US:en` for English-first coverage
  (centralized as a single tuple for future language support).
- **Domain-OR Batching (`_MAX_DOMAINS_PER_QUERY = 6`):** Groups up to 6 configured domains per HTTP request using
  `(site:d1 OR site:d2 ...) <query>` (plus `when:<recency_days>d` when `recency_days > 0`). Combining domains keeps URLs
  compact, minimizes HTTP requests (typically 1–2 per search), avoids rate limiting, and lets Google rank the most
  relevant stories across publications.
- **Fair Hit Capping (`_MAX_HITS_PER_SEARCH = 20`):** Caps total hits per call to
  `min(max(request.max_results * 2, 10), 20)` and divides the cap fairly across batches (`per_batch_cap`) so later
  batches are never starved while keeping the Researcher AI prompt and semantic reranking fast.
- **Source Attribution & English Guard:** Matches `<source url>` against the batch's `TrendSource.target` via
  `_matches_domain`, inherits `source_name` and `category`, strips trailing `" - <Publisher>"` suffixes from titles,
  parses RFC-2822 `pubDate` into `YYYY-MM-DD`, deduplicates URLs, and rejects non-English hits via
  [`resources/lexicons/non_english_subdomains.txt`](../../resources/lexicons/non_english_subdomains.txt),
  [`resources/lexicons/non_english_path_prefixes.txt`](../../resources/lexicons/non_english_path_prefixes.txt), and
  `_NON_LATIN_SCRIPT_RE`.
- **Recency Relaxation Fallback:** If `request.recency_days > 0` returns 0 hits with no network errors, retries **once**
  without `when:` on the same domains and appends `"No results found in the last N day(s); broadened to any time."`.
- **Canonical URL Resolution (`resolve_google_news_url`, `resolve_trend_item_urls`):** Google News RSS `<link>` values
  are opaque `news.google.com/rss/articles/...` redirect tokens. After the Researcher AI synthesizes and grounds the
  final items, `resolve_trend_item_urls` concurrently resolves each unique Google News token (supporting both legacy
  base64 tokens and Google's 2-step `batchexecute` handshake with a 5s per-URL timeout and graceful fallback) so the UI
  and generated LinkedIn posts receive clean canonical publisher URLs.
- **Simple Generic Error Handling:** Each batch fetch/parse is wrapped in a single `try ... except Exception` (logged
  with `exc_info=True`). If all batches fail, returns a single clean user-facing warning without leaking raw tracebacks.

## Swapping Search Tool Adapters

Because the researcher depends only on `TrendSearchTool` (`search(request: TrendResearchRequest) -> TrendResearchResult`),
alternative backends can be wired in [app_context.py](../../app_context.py) without changing domain or use-case code.

### External Boundaries

1. [TrendSearchTool](../../domain/trends.py), [TrendResearchRequest](../../domain/trends.py),
   [TrendResearchResult](../../domain/trends.py), and [TrendItem](../../domain/trends.py) (from domain).
2. [`resources/lexicons/`](../../resources/lexicons/): non-English subdomain and path-prefix lexicons.
