# Developer & Architecture Reference

> **Audience**: Maintainers, contributors, and AI coding agents. For end-user installation and usage, see the root [README.md](../README.md).

## Architecture Overview

LinkedIn Post Studio follows a **Hexagonal (Ports & Adapters)** layout: core domain models and protocols have zero dependencies on CrewAI, LLM SDKs, SQLite, Google News RSS, NiceGUI, or Click.

```mermaid
flowchart LR
    GUI["ui/gui (NiceGUI)"] --> UC["use_case/*"]
    CLI["ui/cli (Click + Rich)"] --> UC
    UC --> DOM["domain/ (Models & Protocols)"]
    AI["adapters/ai_workflow (CrewAI)"] -.implements.-> DOM
    WEB["adapters/web_research (Google News RSS)"] -.implements.-> DOM
    EMB["adapters/embedding (Sentence-Transformers)"] -.implements.-> DOM
    DB["adapters/persistence (SQLite + FTS5)"] -.implements.-> DOM
    CFG["config.py + config_store.py + app_context.py"] --> GUI
    CFG --> CLI
    CFG --> UC
```

Detailed C4 component diagrams live in [src/linkedin_post_studio/README.md](../src/linkedin_post_studio/README.md).

---

## Module-by-Module Map

| Module | Responsibilities | Key Design Choices & Invariants | Technologies | Docs |
|---|---|---|---|---|
| `config.py`, `config_store.py`, `app_context.py`, `logging_setup.py` | Settings loading, atomic TOML persistence, dependency wiring, live reload, rotating GUI log setup & pub/sub observers (`config_changed`, `posts_changed`). | Centralized `LlmProviderSpec`, `DEFAULT_TREND_SOURCES`, `EMBEDDING_MODEL_PRESETS`. Secrets isolated in `APP_DIR/secrets.toml` (`0o600`); `[researcher_llm]` never falls back to `[writer_llm]`. Busy-task guard blocks `storage.db_path` reloads mid-job. | Pydantic Settings, `tomli-w`, `platformdirs` | *(below)* |
| `domain/` | Pure domain models (`Post`, `Draft`, `DraftContext`, `TrendItem`, `TrendEvidence`, `TopicCluster`, queries) and port protocols (`PostStorage`, `PostEmbeddingStorage`, `EmbeddingGenerator`, `DraftWriter`, `TrendSearchTool`, `TrendResearcher`). | Zero framework/IO imports. `post_helpers.py` owns `create_post`, `sanitize_body`, `extract_hashtags`, and Markdown → Unicode formatting. | Pydantic v2 | [domain/README.md](../src/linkedin_post_studio/domain/README.md) |
| `resources/` | Maintainer-editable lexicon `.txt` files under `resources/lexicons/` (`stopwords_en.txt`, `label_fillers_en.txt`, `acronyms.txt`, `non_english_subdomains.txt`, `non_english_path_prefixes.txt`). | Loaded via stdlib `importlib.resources` + `@cache` as immutable `frozenset` / `MappingProxyType`—shared across FTS, keyword extraction, semantic labeling, and English search filtering. | stdlib `importlib.resources` | — |
| `use_case/drafting/` | Hybrid context retrieval (`DraftContextService`) and draft orchestration (`DraftService`). | Combines SQLite FTS5 + dense semantic similarity via Reciprocal Rank Fusion (RRF) and word-count proximity; separates Voice (human posts) from Knowledge references. | Pure Python | [drafting/README.md](../src/linkedin_post_studio/use_case/drafting/README.md) |
| `use_case/insights/` | Hashtag & local semantic topic clustering (`InsightsService`, `semantic_clustering.py`). | Mean-centered pure-`numpy` UPGMA cosine clustering + weighted c-TF-IDF / centroid reranking (100% local, zero LLM calls) and stale-embedding detection (`count_stale_embeddings`). | Pure Python, NumPy | [insights/README.md](../src/linkedin_post_studio/use_case/insights/README.md) |
| `use_case/trends/` | KeyBERT-style keyword extraction (`keyword_extractor.py`), multi-area trend research (`TrendResearchService`), and semantic relevance ranking (`ranking.py`). | Short single-sentence fast path skips embedding; `research_groups` validates areas up front (fail-fast), dedups URLs/warnings, and ranks once. | Pure Python + `EmbeddingGenerator` | [trends/README.md](../src/linkedin_post_studio/use_case/trends/README.md) |
| `use_case/post_management/` | Atomic post + embedding writes, deletes, and batch stale re-embedding (`PostStoreManagementService`). | Coordinates `PostStorage` + `PostEmbeddingStorage` inside `UnitOfWork`, including `reembed_stale_posts(embedding_model)`. | Pure Python | [post_management/README.md](../src/linkedin_post_studio/use_case/post_management/README.md) |
| `use_case/linkedin_ingestion/` | LinkedIn `Shares.csv` parsing, mapping, and batch import. | Two-step preview & commit; normalizes Unicode/CSV quote artifacts via `sanitize_body`. | stdlib `csv` | [linkedin_ingestion/README.md](../src/linkedin_post_studio/use_case/linkedin_ingestion/README.md) |
| `adapters/ai_workflow/` | `WriterCrew` (`CrewaiDraftWriter`) and `ResearcherCrew` (`CrewaiTrendResearcher`), LLM factory, prompt formatting, and error redaction. | Raw provider errors are translated and redacted in `llm_errors.py` (no keys or raw JSON in UI/CLI). `CrewaiSearchTool` caps searches at 3 calls and records authoritative `seen_hits` so `source_name`, `category`, `published_at`, and URLs are deterministically grounded. | CrewAI (Gemini, OpenAI, Anthropic, Ollama) | [ai_workflow/README.md](../src/linkedin_post_studio/adapters/ai_workflow/README.md) |
| `adapters/web_research/` | Keyless web search (`GoogleNewsRssSearchTool`). | Pure-stdlib Google News RSS (`en-US`), domain-OR batching (up to 6 domains/request), bounded hit cap (max 20), recency-relaxation retry, `<source url>` attribution, and English-only filtering. | stdlib `urllib` + `xml.etree` | [web_research/README.md](../src/linkedin_post_studio/adapters/web_research/README.md) |
| `adapters/embedding/` | Local dense embeddings (`PyTorchEmbeddingGenerator`). | Default `BAAI/bge-base-en-v1.5` (~440 MB, 768-d; `bge-large` available as preset); batched `embed_texts`; auto-detects `cuda`/`mps`/`cpu`. | `sentence-transformers`, PyTorch, NumPy | [embedding/README.md](../src/linkedin_post_studio/adapters/embedding/README.md) |
| `adapters/persistence/` | SQLite storage, FTS5 full-text search, cosine vector retrieval, and hashtag clustering. | Strict `model_name` + `dimensions` filtering on embeddings; WAL + FK constraints; triggers keep FTS5 synchronized. | SQLite3, NumPy | [persistence/README.md](../src/linkedin_post_studio/adapters/persistence/README.md) |
| `ui/gui/` | Native desktop studio (`lips-gui`, powered by NiceGUI + `pywebview`): Draft workspace, Context Studio (Voice/Knowledge/Trends with Stop button), Posts (Add/Import/Edit/Delete), Insights, Config. | Thin NiceGUI views backed by NiceGUI-free `*_state.py` / `helpers.py` modules for unit testing. Standalone native window by default (browser fallback via `LIPS_BROWSER=1`), localhost-only (`127.0.0.1`), `GuiDraftSession` reload persistence, bundled `assets/{logo.png,app.icns,app.ico}`, light & blue-grey dark themes. | NiceGUI, `pywebview` | [gui/README.md](../src/linkedin_post_studio/ui/gui/README.md) |
| `ui/cli/` | Command-line interface (`lips`): `show-config`, `import-csv`, `list-posts`, `insights`, `draft`, `research`. | Shares `AppContext` & config resolution with GUI; `--offline` & `--dry-run` support. | Click, Rich | [cli/README.md](../src/linkedin_post_studio/ui/cli/README.md) |

---

## Configuration

Configuration is loaded by [config.py](../src/linkedin_post_studio/config.py) and written atomically by [config_store.py](../src/linkedin_post_studio/config_store.py).

### 1. Config & Secrets File Resolution

The active `config.toml` path is resolved in order (first match wins):

1. **`LIPS_CONFIG` environment variable** (when set and non-blank).
2. **`./config.toml`** in the current working directory (if the file exists — local dev mode).
3. **OS user app directory (`APP_DIR / "config.toml"`)**, via `platformdirs.user_data_path("linkedin-post-studio", appauthor=False)`:
   - macOS: `~/Library/Application Support/linkedin-post-studio/`
   - Linux: `~/.local/share/linkedin-post-studio/`
   - Windows: `%LOCALAPPDATA%\linkedin-post-studio\`

Secrets (`[writer_llm].api_key`, `[researcher_llm].api_key`) are **always** stored in `APP_DIR / "secrets.toml"` (`0o600`), never in `config.toml`.

### 2. 12-Factor Precedence & Environment Variables

Precedence (highest to lowest): **Environment variables** → **`APP_DIR/secrets.toml`** → **Resolved `config.toml`** → **Built-in defaults**. Env-overridden fields display a locked `Set via <ENV_VAR>` badge in the GUI.

| Environment Variable      | Scope     | Default      | Description                                                                                        |
|---------------------------|-----------|--------------|----------------------------------------------------------------------------------------------------|
| `LIPS_CONFIG`             | CLI & GUI | *(auto)*     | Explicit path to `config.toml`, bypassing `./config.toml` and `APP_DIR / "config.toml"`.           |
| `LIPS_PORT`               | GUI       | `8080`       | Preferred `127.0.0.1` port (`1–65535`). Automatically falls back to a free localhost port if busy. |
| `LIPS_BROWSER`            | GUI       | `0`          | Set to `1` to open in the default web browser instead of the native desktop window.                |
| `LIPS_NO_BROWSER`         | GUI       | `0`          | Set to `1` to run headless on localhost without opening a native window or browser.                |
| `LIPS_DEV_RELOAD`         | GUI (dev) | `0`          | Set to `1` to enable NiceGUI/Uvicorn live reload watching `src/`.                                  |
| `WRITER_LLM__API_KEY`     | CLI & GUI | *(unset)*    | Writer LLM provider API key (overrides `secrets.toml`).                                            |
| `WRITER_LLM__<FIELD>`     | CLI & GUI | *(see file)* | Override writer `API_KEY`, `MODEL`, `BASE_URL`, `TEMPERATURE` (default `0.65`), or `MAX_TOKENS`.   |
| `RESEARCHER_LLM__API_KEY` | CLI & GUI | *(unset)*    | Researcher LLM provider API key (never falls back to `WRITER_LLM`).                                |
| `RESEARCHER_LLM__<FIELD>` | CLI & GUI | *(see file)* | Override researcher `API_KEY`, `MODEL`, `BASE_URL`, `TEMPERATURE` (default `0.2`), or `MAX_TOKENS`. |
| `TRENDS__<FIELD>`         | CLI & GUI | *(see file)* | Override `MAX_RESULTS` (`1–10`), `RECENCY_DAYS` (`0–365`; `0` = any time), or `SOURCES` (JSON).    |
| `DRAFTING__<FIELD>`       | CLI & GUI | *(see file)* | Override `VOICE_EXAMPLES_COUNT`, `KNOWLEDGE_EXAMPLES_COUNT`, or `DRAFT_HISTORY_LIMIT`.             |
| `EMBEDDING__<FIELD>`      | CLI & GUI | *(see file)* | Override `MODEL_NAME`, `LOCAL_MODEL_PATH`, or `DEVICE` (`auto`, `cpu`, `cuda`, `mps`).             |
| `STORAGE__<FIELD>`        | CLI & GUI | *(see file)* | Override `DB_PATH` or `POST_GET_ALL_PAGE_SIZE`.                                                    |
| `LOGGING__<FIELD>`        | GUI       | *(see file)* | Override `FILE_PATH` (default `APP_DIR/logs/lips-gui.log`), `MAX_SIZE_MB` (`1–50`), or `BACKUP_COUNT` (`1–10`). |

### 3. Supported LLM Providers

Configured independently for `[writer_llm]` and `[researcher_llm]` in `<provider>/<model>` format:
- **Google Gemini**: e.g. `gemini/gemini-3.5-flash-lite` (default), `gemini/gemini-3.8-flash`, `gemini/gemini-4-hydrogen`, `gemini/gemini-4-neon`, `gemini/gemini-4-carbon` (`temperature` `0.0–2.0`)
- **OpenAI (ChatGPT)**: e.g. `openai/gpt-6.2-sol`, `openai/gpt-6.2-astra`, `openai/gpt-6.1-terra`, `openai/gpt-6-luna`, `openai/gpt-5.4`, `openai/gpt-5.4-mini` (`temperature` `0.0–2.0`)
- **Anthropic (Claude)**: e.g. `anthropic/claude-sonnet-5-5`, `anthropic/claude-opus-5-5`, `anthropic/claude-haiku-5-5`, `anthropic/claude-fable-5-2`, `anthropic/claude-sonnet-4-6`, `anthropic/claude-opus-4-6` (`temperature` `0.0–1.0`)
- **Ollama (Local)**: e.g. `ollama/llama3.2`, `ollama/qwen2.5:7b`, `ollama/gemma3:4b`, `ollama/mistral` (no API key required; defaults to `base_url = "http://localhost:11434"`, `temperature` `0.0–2.0`)

### 4. Logs & Troubleshooting

When launched from a desktop app/shortcut (no attached terminal), the GUI writes rotating logs (`2 MB × 3` backups by default) to:
- **macOS**: `~/Library/Application Support/linkedin-post-studio/logs/lips-gui.log`
- **Linux**: `~/.local/share/linkedin-post-studio/logs/lips-gui.log`
- **Windows**: `%LOCALAPPDATA%\linkedin-post-studio\logs\lips-gui.log`

Inspect or tune the log path, rotation size, and backup count under **Config → Advanced Settings → Logging** (or via `LOGGING__<FIELD>` env vars), or run `lips-gui` from a terminal for live console output.

---

## Local Development, Quality Gates & Releases

```bash
uv sync
uv run pre-commit install

# Local GUI with live reload (point LIPS_CONFIG to /tmp so tracked ./config.toml stays clean)
LIPS_DEV_RELOAD=1 LIPS_CONFIG=/tmp/lips-dev.toml uv run python -m linkedin_post_studio.ui.gui.app

# Test the desktop installer locally from your working tree (or a built wheel in dist/)
LIPS_INSTALL_SPEC=. scripts/install.sh

# Quality gates
uv run ruff check . && uv run ruff format --check .
uv run mypy src
uv run pytest
```

### CI & Release Automation
- **[.github/workflows/ci.yml](../.github/workflows/ci.yml)**: Runs `ruff`, `mypy`, `pytest` (with coverage + SonarCloud), builds wheel/sdist, verifies `pip` wheel install & bundled assets, and smoke-tests `scripts/install.sh`, non-AI `lips` commands, and headless `lips-gui` HTTP 200.
- **[.github/workflows/release.yml](../.github/workflows/release.yml)**: Triggered on `v*.*.*` tags; validates tag matches `pyproject.toml`, builds `dist/`, publishes to PyPI via OIDC Trusted Publishing (`environment: pypi`), and creates the GitHub Release attaching `dist/*`, `scripts/install.sh`, and `scripts/install.ps1`.
