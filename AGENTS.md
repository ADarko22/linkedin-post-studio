# Project Instructions

## Commands

- Install / sync deps: `uv sync` (or `pip install -e ".[dev]"`)
- Run tests: `pytest`
- Lint & format: `ruff check . && ruff format --check .`
- Type check: `mypy src`

## Architecture & Boundaries

- Keep core domain logic isolated from framework/LLM client code (CrewAI, Gemini/OpenAI/Anthropic SDKs, SQLite, file/API adapters belong
  in outer layers).
- Keep LLM provider metadata (`LlmProviderSpec`) and defaults centralized in `config.py`; never write secrets into `config.toml` (secrets live in `APP_DIR / "secrets.toml"` with `0o600`) and keep tracked `./config.toml` free of local absolute paths.
- Translate and redact raw LLM provider errors in `adapters/ai_workflow/llm_errors.py` so raw JSON payloads or key fragments never reach UI/CLI output.
- Never publish or post externally automatically; outputs must remain local drafts for human review.

## GUI (NiceGUI) Conventions

- Test GUI behavior through NiceGUI-free `*_state.py` / `helpers.py` unit tests; avoid headless NiceGUI DOM tests poking private widget internals.
- Use `layout.on_client_delete(...)` (`client.on_delete`), not `on_disconnect`, for observer/task cleanup.
- Call `ui.notify(...)` before `.clear()`ing a container that holds the clicked control, and check `.is_deleted` after `await` before mutating widgets or notifying.
- Pass `list[str]` (not `dict`) to `ui.select(..., with_input=True, new_value_mode="add-unique")`, and pass `ctx=ctx` to every `run_blocking(...)` call so active jobs guard `AppContext.reload_config()`.
- For local live-reload, run `LI2P_DEV_RELOAD=1 uv run python -m linkedin_idea_to_post.ui.gui.app` (not `uv run li2p-gui`).

## Workflow Rules

- Before modifying more than 2 files, propose a brief plan and list affected modules.
- Every bug fix or non-trivial new behavior must include or update focused, meaningful unit tests under `tests/` (do not add tests for pure data models, Pydantic field bounds, or thin pass-through wiring).
- Run `pytest` and linter checks before concluding any implementation task.
- Update or generate documentation (including any added/changed environment variables and config resolution rules) relevant to the architecture, operation, configuration and usage of the application.