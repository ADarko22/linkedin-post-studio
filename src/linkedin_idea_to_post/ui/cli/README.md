# linkedin-idea-to-post - CLI (`li2p`)

Command-line interface for inspecting configuration, researching recent industry trends, importing historical posts,
browsing stored posts, and generating LinkedIn post drafts.

## Requirements & Running

Requires Python `>=3.12,<3.14` and `uv` (or an installed `li2p` entry point).

```bash
# Installed via uv tool / pipx
li2p --help

# Or from a local repo checkout
uv run li2p --help
```

## Commands

| Command       | Description                                                                                               |
|---------------|-----------------------------------------------------------------------------------------------------------|
| `show-config` | Show active application settings—including `[writer_llm]`, `[researcher_llm]`, and `[trends]` (with configured sources)—with API keys always masked. |
| `draft`       | Generate a LinkedIn draft from an input idea using retrieved voice/knowledge context and CrewAI (supports `--dry-run`, `--offline`, and `--trends`, which runs fail-fast trend research before drafting and works with `--offline` and `--dry-run`). Longer ideas automatically extract semantic keywords and display `Trend keywords:` in the output context. |
| `research`    | Research and synthesize Trend Briefs for a topic across configured web sources (supports `--source`, `--max-results`, `--recency-days` `0–365` where `0` = any time, `--offline`). Automatically extracts semantic keywords from longer ideas/drafts (passing concise single-sentence topics straight through) and renders Trend Analysis, Key Takeaways, LinkedIn Angle, and verified Sources. |
| `import-csv`  | Import historical posts from a LinkedIn export CSV (such as `Shares.csv`; supports `--commit`, `--verbose`).                            |
| `list-posts`  | List posts stored in the local SQLite database (supports `--hashtag`, `--sort`, `--limit`).                                             |
| `insights`    | Show post counts grouped by hashtag (supports `--sort`, `--limit`, `--page`).                                                           |

## Configuration

The CLI shares the same configuration resolution (`LI2P_CONFIG` → `./config.toml` → `APP_DIR / "config.toml"`),
`APP_DIR / "secrets.toml"` secret storage, and 12-factor `SECTION__FIELD` environment-variable precedence as the GUI.
See the root [README](../../../../README.md#configuration) for details.

## Examples

```bash
li2p show-config
li2p import-csv path/to/Shares.csv --commit
li2p list-posts --hashtag python --sort asc -n 5 -I
li2p insights --sort desc --limit 20 --page 1
li2p draft "Why boring architectures beat over-engineered microservices" --dry-run
li2p draft "AI coding agents in production" --trends --dry-run
li2p research "AI coding agents" --offline
li2p research "AI coding agents" --source "Tech.eu" --source "Euronews" --max-results 5 --recency-days 0
```
