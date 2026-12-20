# LinkedIn Post Studio (`lips` / `lips-gui`)

A local-first AI studio powered by **CrewAI** (supporting **Google Gemini**, **OpenAI / ChatGPT**, and
**Anthropic / Claude**) that retrieves relevant past posts (combining full-text search, semantic embeddings, rank
fusion, and word-count proximity), researches fresh web trends, and drafts LinkedIn posts in your own voice.

## Quick Start (5 Minutes)

### 1. Install

Pick whichever method fits your machine:

- **One-line installer (recommended — no Python or `uv` required)**
  - **macOS / Linux**:
    ```bash
    curl -fsSL https://github.com/ADarko22/linkedin-post-studio/releases/latest/download/install.sh | sh
    ```
  - **Windows (PowerShell)**:
    ```powershell
    irm https://github.com/ADarko22/linkedin-post-studio/releases/latest/download/install.ps1 | iex
    ```
- **With `pipx`** *(Python `3.12` or `3.13`)*:
  ```bash
  pipx install linkedin-post-studio
  ```
- **With `uv`**:
  ```bash
  uv tool install --python 3.12 linkedin-post-studio
  ```
- **With `pip`** *(Python `3.12` or `3.13`, inside a virtual environment)*:
  ```bash
  python -m venv .venv
  source .venv/bin/activate   # Windows: .venv\Scripts\activate
  pip install linkedin-post-studio
  ```

### 2. Launch & Draft

1. Start the local web studio:
   ```bash
   lips-gui
   ```
2. Open **Config → Edit** and add your **AI Writer** API key (and optionally an **AI Researcher** API key for Trends Research).
3. Open **Posts** and paste 2–3 past LinkedIn posts via **+ Add Post** (or import your LinkedIn `Shares.csv` export via **Import**) so Voice & Knowledge matching can learn your style. *(First embedding use downloads the default `BAAI/bge-base-en-v1.5` model, ~440 MB.)*
4. Open **Draft**, enter an idea, open **Draft Context** to review Voice, Knowledge, and Trends Research, and click **Generate**.

## Local-First & Privacy

- **100% local archive**: Your posts, embeddings, and config live locally on your machine in SQLite (`APP_DIR / "archive.db"`).
- **Isolated secrets**: API keys are stored only in `APP_DIR / "secrets.toml"` (`0o600` permissions) and never written to `config.toml`.
- **Human-in-the-loop only**: LinkedIn Post Studio **never** posts to LinkedIn automatically—every draft stays local for you to review, copy, and publish yourself.
- **Localhost only**: `lips-gui` binds strictly to `127.0.0.1`.

## Interfaces

- **CLI (`lips`)**: See [CLI Documentation](src/linkedin_post_studio/ui/cli/README.md)
- **GUI (`lips-gui`)**: See [GUI Documentation](src/linkedin_post_studio/ui/gui/README.md)

## How It Works

1. **Context Selection (`DraftContextService`)**: Embeds your idea, runs full-text and semantic retrieval over stored
   posts, fuses rankings, and selects voice examples (human-authored posts tuned by style/length) and knowledge
   references (contextual posts with explicit stances).
2. **Draft Generation (`DraftService` + CrewAI)**: Injects the core idea, tuned voice examples, stance-annotated
   knowledge posts, and optional researched trends (`<trend_context>` via `lips draft --trends` or the GUI Draft
   Context Studio) into `WriterCrew` to produce a LinkedIn-ready draft.
3. **Trends Research (`TrendResearchService` + CrewAI)**: Searches configured web domains (`web_domain` via DuckDuckGo)
   for recent developments on a topic via `lips research`, attaches grounded trend items directly to `DraftContext`
   via `lips draft --trends`, or curates them interactively in the GUI Draft Context Studio (**Trends Research** pane)
   with sources and researcher LLM settings editable in the GUI **Config** tab. See
   [Trends Research Documentation](src/linkedin_post_studio/use_case/trends/README.md).
4. **Persistence & Import**: Stores and queries posts locally in SQLite and supports importing historical posts from
   CSV (`Shares.csv`).

## Requirements & Local Development

- **Python**: `>=3.12,<3.14`
- **Package manager**: [`uv`](https://docs.astral.sh/uv/) (`brew install uv`)

Run from a local clone:

```bash
uv sync
uv run lips-gui
```

### Configuration

Configuration is loaded by `AppConfig` ([config.py](src/linkedin_post_studio/config.py)) and persisted atomically by
[config_store.py](src/linkedin_post_studio/config_store.py).

#### 1. Config & Secrets File Resolution

The active `config.toml` path is resolved in order (first match wins):

1. **`LIPS_CONFIG` environment variable** (when set and non-blank).
2. **`./config.toml`** in the current working directory (if the file exists).
3. **OS user app directory (`APP_DIR / "config.toml"`)**, resolved via
   `platformdirs.user_data_path("linkedin-post-studio", appauthor=False)`:
    - macOS: `~/Library/Application Support/linkedin-post-studio/config.toml`
    - Linux: `~/.local/share/linkedin-post-studio/config.toml`
    - Windows: `%LOCALAPPDATA%\linkedin-post-studio\config.toml`

API keys are **never** written into `config.toml`. Secrets (both `[writer_llm].api_key` and `[researcher_llm].api_key`)
are stored separately in `APP_DIR / "secrets.toml"` with `0o600` permissions so credentials are never accidentally
committed to a repository. `[researcher_llm]` uses its own API key with **no fallback** to `[writer_llm].api_key`.

#### 2. Local Project (Development) vs. Installed App (End-User)

- **Installed / Non-Development Mode** (e.g. `uv tool install` run from outside the repo):
    - No `./config.toml` is present, so all files live cleanly under `APP_DIR` (`config.toml`, `secrets.toml`,
      `archive.db`, and `models/<model-slug>/`).
    - On first launch without an API key, the GUI shows a banner in the **Draft** tab that opens **Config** directly in
      Edit mode.
- **Local Development Mode** (e.g. `uv run lips-gui` from the repo root):
    - `./config.toml` in the repository root is auto-discovered.
    - Saving in the GUI writes non-secret settings to `./config.toml` (while secrets still go to
      `APP_DIR / "secrets.toml"`).
    - To avoid modifying the git-tracked `./config.toml` while developing, point `LIPS_CONFIG` to a separate file (e.g.
      `LIPS_CONFIG=/tmp/lips-dev.toml uv run lips-gui`).

#### 3. Precedence & Environment Variables

Settings follow 12-factor precedence (highest to lowest):

1. **Process environment variables** (`SECTION__FIELD`, case-insensitive; blank/whitespace values are ignored).
2. **`APP_DIR / "secrets.toml"`** (secret values such as `[writer_llm].api_key` and `[researcher_llm].api_key`).
3. **Resolved `config.toml`** (non-secret settings, including `[trends]` settings and default `[[trends.sources]]`
   entries, plus `[researcher_llm]` model/temperature/max_tokens).
4. **Built-in defaults** in `config.py` (including `embedding.device = "auto"`, model-derived cache paths, default
   `[researcher_llm].temperature = 0.2`, and default `[trends].sources` web domains).

Any setting overridden by an environment variable is locked in the GUI **Config** tab with a `Set via <ENV_VAR>` badge
(the GUI **Config** tab edits `writer_llm`, `researcher_llm`, `trends`, `drafting`, `embedding`, and `storage`).

| Environment Variable      | Scope     | Default      | Description                                                                                        |
|---------------------------|-----------|--------------|----------------------------------------------------------------------------------------------------|
| `LIPS_CONFIG`             | CLI & GUI | *(auto)*     | Explicit path to `config.toml`, bypassing `./config.toml` and `APP_DIR / "config.toml"`.           |
| `LIPS_PORT`               | GUI       | `8080`       | Preferred `127.0.0.1` port (`1–65535`). Falls back automatically to a free localhost port if busy. |
| `LIPS_NO_BROWSER`         | GUI       | `0`          | Set to `1` to disable automatically opening the browser on `lips-gui` startup.                     |
| `LIPS_DEV_RELOAD`         | GUI (dev) | `0`          | Set to `1` to enable NiceGUI/Uvicorn live reload watching `src/` during development.               |
| `WRITER_LLM__API_KEY`     | CLI & GUI | *(unset)*    | Writer LLM provider API key (overrides `secrets.toml`).                                            |
| `WRITER_LLM__<FIELD>`     | CLI & GUI | *(see file)* | Override writer `API_KEY`, `MODEL`, `TEMPERATURE`, or `MAX_TOKENS`.                                |
| `RESEARCHER_LLM__API_KEY` | CLI & GUI | *(unset)*    | Researcher LLM provider API key (overrides `secrets.toml`; never falls back to `WRITER_LLM`).      |
| `RESEARCHER_LLM__<FIELD>` | CLI & GUI | *(see file)* | Override researcher `API_KEY`, `MODEL`, `TEMPERATURE` (default `0.2`), or `MAX_TOKENS`.            |
| `TRENDS__<FIELD>`         | CLI & GUI | *(see file)* | Override `MAX_RESULTS` (`1–10`), `RECENCY_DAYS` (`0–365`; `0` = any time), or `SOURCES` (JSON).    |
| `DRAFTING__<FIELD>`       | CLI & GUI | *(see file)* | Override `VOICE_EXAMPLES_COUNT`, `KNOWLEDGE_EXAMPLES_COUNT`, or `DRAFT_HISTORY_LIMIT`.             |
| `EMBEDDING__<FIELD>`      | CLI & GUI | *(see file)* | Override `MODEL_NAME`, `LOCAL_MODEL_PATH`, or `DEVICE` (`auto`, `cpu`, `cuda`, `mps`).             |
| `STORAGE__<FIELD>`        | CLI & GUI | *(see file)* | Override `DB_PATH` or `POST_GET_ALL_PAGE_SIZE`.                                                    |

#### 4. Supported LLM Providers

Set `[writer_llm].model` and `[researcher_llm].model` independently using CrewAI's `<provider>/<model>` format and
provide the matching provider API key for each section in `APP_DIR / "secrets.toml"` (or via `WRITER_LLM__API_KEY` /
`RESEARCHER_LLM__API_KEY`; `[researcher_llm]` does not fall back to `[writer_llm].api_key`):

- **Google Gemini**: e.g. `gemini/gemini-3.5-flash-lite` (default), `gemini/gemini-3.8-flash`,
  `gemini/gemini-4-hydrogen`, `gemini/gemini-4-neon`, `gemini/gemini-4-carbon` (`temperature` `0.0–2.0`)
- **OpenAI (ChatGPT)**: e.g. `openai/gpt-6.2-sol`, `openai/gpt-6.2-astra`, `openai/gpt-6.1-terra`, `openai/gpt-6-luna`,
  `openai/gpt-5.4`, `openai/gpt-5.4-mini` (`temperature` `0.0–2.0`)
- **Anthropic (Claude)**: e.g. `anthropic/claude-sonnet-5-5`, `anthropic/claude-opus-5-5`, `anthropic/claude-haiku-5-5`,
  `anthropic/claude-fable-5-2`, `anthropic/claude-sonnet-4-6`, `anthropic/claude-opus-4-6` (`temperature` `0.0–1.0`)

## Development Commands

| Task          | Tool     | Command                   |
|---------------|----------|---------------------------|
| Type checking | `mypy`   | `uv run mypy src`         |
| Linting       | `ruff`   | `uv run ruff check --fix` |
| Formatting    | `ruff`   | `uv run ruff format`      |
| Testing       | `pytest` | `uv run pytest`           |

Install pre-commit hooks:

```bash
uv run pre-commit install
```

## Dependencies

| Dependency                                                                                                                           | Usage                                            | Scope                   |
|--------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------|-------------------------|
| [Click](https://github.com/pallets/click)                                                                                            | CLI commands and options                         | `ui/cli/`               |
| [Rich](https://github.com/Textualize/rich)                                                                                           | Formatted terminal output                        | `ui/cli/`               |
| [NiceGUI](https://nicegui.io/)                                                                                                       | Browser-based GUI                                | `ui/gui/`               |
| [CrewAI](https://github.com/crewaiinc/crewai)                                                                                        | Writer and trend researcher agent/task orchestration | `adapters/ai_workflow/` |
| [`ddgs`](https://pypi.org/project/ddgs/)                                                                                             | Keyless DuckDuckGo web search for trend research     | `adapters/web_research/` |
| [NumPy](https://numpy.org/)                                                                                                          | Vector math and embedding serialization          | `adapters/embedding/`   |
| [Sentence-Transformers](https://www.sbert.net/) & [PyTorch](https://pytorch.org/)                                                    | Dense semantic embeddings (`cpu`, `cuda`, `mps`) | `adapters/embedding/`   |
| [Pydantic](https://github.com/pydantic/pydantic) & [Pydantic Settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/) | Domain models, validation, and TOML/env settings | `domain/`, `config.py`  |
| [tomli-w](https://github.com/hukkin/tomli-w)                                                                                         | Atomic TOML writing for config and secrets       | `config_store.py`       |
| [platformdirs](https://github.com/platformdirs/platformdirs)                                                                         | OS-standard user config and data directories     | `config.py`             |

## Feedback & Bug Reports

Found a bug or have ideas to improve the workflow? Please open an issue using the templates in
[GitHub Issues](https://github.com/ADarko22/linkedin-post-studio/issues/new/choose) and include your `lips --version`
output (also shown in the GUI **Config** header).
