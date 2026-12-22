# linkedin-post-studio - GUI (`lips-gui`)

Native desktop [NiceGUI](https://nicegui.io/) + `pywebview` interface for drafting posts, inspecting and managing
stored posts, importing CSV archives, and editing application configuration (with optional browser mode via
`LIPS_BROWSER=1`).

## Requirements & Running

Requires Python `>=3.12,<3.14` and `uv` (or an installed `lips-gui` entry point).

```bash
# Installed via uv tool / pipx (uses OS user app directory for config, secrets, DB, models)
lips-gui

# Or from a local repo checkout (auto-discovers ./config.toml)
uv run lips-gui

# Development with live reload and an isolated config file
# (use `python -m` because uv's `lips-gui` wrapper uses an `__main__`-only guard)
LIPS_DEV_RELOAD=1 LIPS_CONFIG=/tmp/lips-dev.toml uv run python -m linkedin_post_studio.ui.gui.app
```

The GUI binds strictly to `127.0.0.1` (localhost only) so the local configuration UI is not exposed on the LAN.

### Launch & Runtime Environment Variables

| Variable          | Default  | Description                                                                                    |
|-------------------|----------|------------------------------------------------------------------------------------------------|
| `LIPS_PORT`       | `8080`   | Preferred localhost port (`1–65535`). Automatically falls back to an available port if busy.   |
| `LIPS_BROWSER`    | `0`      | Set to `1` to open in the default web browser instead of the native desktop window.            |
| `LIPS_NO_BROWSER` | `0`      | Set to `1` to run headless without opening a native window or browser (used by CI smoke test). |
| `LIPS_DEV_RELOAD` | `0`      | Set to `1` to enable NiceGUI/Uvicorn auto-reload watching `src/` during local development.     |
| `LIPS_CONFIG`     | *(auto)* | Explicit path to `config.toml` (overrides both `./config.toml` and `APP_DIR / "config.toml"`). |

### Configuration Resolution (Development vs. Installed)

* **Installed / Non-Development**: When no `./config.toml` exists in the current working directory (and `LIPS_CONFIG` is
  unset), `lips-gui` reads and writes `config.toml` under the OS user app directory
  (`platformdirs.user_data_path("linkedin-post-studio", appauthor=False)`), alongside `archive.db` and `models/`.
* **Local Development**: Running from the repository root discovers `./config.toml`. Set `LIPS_CONFIG` if you want to
  test settings without modifying the git-tracked `./config.toml`.
* **Secrets Isolation**: API keys saved in the GUI are always stored in `APP_DIR / "secrets.toml"` (`0o600`).
* **12-Factor Env Overrides**: Any `SECTION__FIELD` environment variable (such as `WRITER_LLM__API_KEY`) takes
  precedence over files and is shown in the **Config** tab with a locked `Set via <ENV_VAR>` badge. See the
  [Developer Guide](../../../../docs/DEVELOPER.md#configuration) for the full configuration reference.

## Architecture

The `ui/gui` package follows a layered UI architecture with NiceGUI-free pure-Python helper/formatting/token/state
modules so view and component modules avoid inline styling and stay unit-testable:

* `theme.css` & `styles.py` — Standalone theme stylesheet (CSS variables for light/dark themes, pastel per-Area color
  tokens, and `.lips-*` classes) loaded by `styles.py` alongside `ThemeColor`, `Props`, `LayoutClass`, and
  `area_color_class`. `styles.py` has zero `nicegui` imports.
* `formatting.py` & `helpers.py` — Pure-Python formatting helpers (status/origin labels, post and trend dates via
  `format_trend_date`, word counts, HTML rendering) and UI logic helpers (`PageCursor`, `PostFilterValues`,
  `filter_posts_by_text`, `apply_unicode_style_to_selection`, `find_textarea_js`, `utf16_offset`, `toggle_post_sort`,
  `run_blocking`, `run_cancellable_blocking`, `TaskTracker`). Zero `nicegui` imports.
* `primitives.py` — Semantic styled NiceGUI widget factories (`row`, `column`, `scroll_box`, `heading`, `text`, `icon`,
  `separator`, `pill`, `formatted_text`, `button`, `icon_button`, `badge`, `text_input`, `date_input`, `textarea`,
  `select_input`, `number_input`, `csv_upload`, `checkbox`, `toggle_group`, `hashtag_scroll_column`, `expansion`,
  `cluster_grid`, `cluster_card`, `notify`, `notify_in`, `copy_to_clipboard`).
* `layout.py` — Structural containers, shells, and reusable chrome (`app_shell` with fixed `100vh` viewport,
  `TabNavigator` with persistent header activity pill, and light/dark theme toggle, `AiActivityBar`, `TabSpec`,
  `page_container`, `split_workspace`, `panel_card`, `modal_dialog`, `confirm_dialog`, `modal_header` / `ModalHeader`,
  `warning_banner`, `api_key_warning_banner`, `studio_empty_state`, `warning_expansion`, `search_results_panel`,
  `filter_menu`, `pagination_bar` / `PaginationBar`, `run_with_disabled`, `run_with_embedding_feedback`,
  `reembed_stale_posts_with_feedback`, `on_client_delete`).
* Reusable feature widgets:
    * `context_mode_picker.py` — `render_context_mode_picker` (trigger pill, inline plain-English effect hint, and
      keyboard-accessible descriptive popover menu for `VoiceTuning` and `KnowledgeStance` with in-place updates).
    * `post_cards.py` — `post_pill`, `post_summary_card`, `context_post_card`, `set_card_muted`, `expandable_post_card`,
      `search_result_card`, `topic_cluster_card`, and `render_post_list`.
    * `post_modals.py` — `PostReaderModal`, `ManagedPostModal`, and `AddPostModal` (using `layout.modal_header` and
      `editor_toolbar`).
    * `import_modal.py` — `ImportPostsModal` (LinkedIn data export guidance + two-step `Shares.csv` upload, preview,
      and commit modal launched from the **Posts** tab).
    * `post_filters.py` & `hashtag_dropdown.py` — `PostFilterMenuButton`, `PostTableHeader`, and
      `HashtagDropdownFilter`.
    * `editor_toolbar.py` — `formatting_toolbar` (Unicode Bold/Italic selection toggles and copy action).
    * `trends_pane.py` & `trend_reader_modal.py` — `TrendsPane` and `TrendReaderModal` (delegated from
      `draft_context_dialog.py`: area-colored interactive topic pills with 1-click in-place Area reassignment (`Auto`
      or enabled area), **Freshness** selector (`Past 24h` / `Past week` / `Past month` / `Past year` / `Any time`),
      inline topic input, additive `Extract topics from Idea`, non-destructive URL-deduplicated result merging with
      explicit `Clear` and accurate added vs already-listed feedback, live `AiActivityBar` stage/elapsed progress with
      **Stop** cancellation, highlighted Trend Brief cards with area badges, and rich `TrendReaderModal` with
      one-click brief Copy, Trend Analysis, Key Takeaways, LinkedIn Angle, and clickable canonical Backing Sources).
    * `config_fields.py`, `config_llm_card.py` & `config_trends_card.py` — shared Config field helpers
      (`render_env_badge`, `render_kv_row`, `field_block`, `render_number_field`, `render_text_field`,
      `render_select_field`), LLM provider/model/API-key edit card (`render_edit_llm_section`), and Trends settings
      card (`render_view_trends` / `render_edit_trends`) used by `config_tab.py`.
* `*_state.py` (`posts_state.py`, `hashtag_picker_state.py`, `insights_state.py`, `draft_context_state.py` including
  `GuiDraftSession` and `TrendKeyword`, `draft_history_state.py`, `import_state.py`, `config_state.py`) — NiceGUI-free
  state and transition logic covered by unit tests under `tests/unit/ui/gui/`.
* `*_tab.py` & `draft_context_dialog.py` & `app.py` — Thin declarative NiceGUI views and the top-level shell
  (`draft_context_dialog.py` delegates the Trends pane and `TrendReaderModal` to `trends_pane.py`).

## Features & Tabs

The header navbar uses icon-only tabs with hover labels in the following order:

* **Draft**: Fixed-height 2-column workspace (`Idea` and `Draft`). Shows a setup banner jumping straight to **Config**
  Edit mode when no writer API key is configured. Enter an idea and open the prominent **Draft Context** button in the
  Idea header (showing live `V · K · T` counts) to curate drafting context via the multi-section `DraftContextDialog`
  studio (**Voice**, **Knowledge**, and **Trends Research**): archive sections offer contextual debounced search,
  breathable two-row post cards with word-count metadata, and descriptive mode pickers (`context_mode_picker.py`)
  showing human labels and plain-English effects for `VoiceTuning` and `KnowledgeStance`; the interactive **Trends
  Research** pane (`trends_pane.py`) displays area-colored interactive topic pills auto-prefilled on **Build Context**
  or when opening **Trends Research** (clicking a pill's area tag reassigns its target Area in place between `Auto` and
  any enabled area, plus inline add/remove controls, an additive **Extract topics from Idea** button, and a **Freshness**
  selector including **Any time** for older/evergreen coverage), shows loading spinners during extraction and research,
  merges synthesized, relevance-ranked Trend Briefs non-destructively (keeping prior checked and unchecked findings
  until explicitly cleared via **Clear**) with area-accent selection highlighting and a rich `TrendReaderModal` (Trend
  Analysis, Key Takeaways, LinkedIn Angle, and clickable Backing Sources), and warns when no researcher API key is
  configured. Active draft text, idea, history, topics, freshness override, and trend briefs are held in a
  localhost-scoped `GuiDraftSession` so closing Context Studio, switching tabs, browser refresh, and Back/Forward
  preserve in-progress work cleanly.
  Generate a draft (or write/paste text directly in the Draft editor), apply LinkedIn-native Unicode Bold/Italic
  formatting to selected text or copy to clipboard via the draft toolbar, navigate the last `N` drafts (restoring their
  saved Voice, Knowledge, and selected Trends context; configured via `[drafting].draft_history_limit`, default `5`),
  and click **Save** to choose the post **Status** (`Draft` / `Published`) and **Source** (`AI Draft` / `AI Edit` /
  `Human`, pre-selected automatically from the active draft state). Saving, editing, deleting, or importing posts
  notifies subscribers so the **Posts** and **Insights** tabs refresh automatically. Drafting limits,
  researcher/trends settings, and API key status reactively update when settings are saved without clearing unsaved
  drafts.
* **Posts**: Reactive search, right-aligned `HashtagDropdownFilter` (debounced prefix DB search, paginated loading,
  `OR`/`AND` match toggle, and in-menu deselect-all icon), toolbar **Add Post** button launching `AddPostModal` (paste a
  post manually with optional URL and `Published`/`Draft` status so new users can test Voice matching right away),
  toolbar **Import** button launching `ImportPostsModal` (with a direct link to LinkedIn's data export page for
  `Shares.csv`, two-step preview/selection, and automatic list refresh on commit), column sorting (`Words`,
  `Created Date`) and filtering (`Origin`, `Status`, `Created Date`) via `PostTableHeader`, concise single-line post
  rows with word count metadata inside a fixed-height scrollable panel, bottom icon pagination, post
  inspection/editing/deleting/copying (with clickable links and Unicode Bold/Italic toolbar) via `ManagedPostModal`, and
  reactive reload when posts change or storage settings (DB path or page size) change.
* **Insights**: Full-viewport, icon-driven topic cluster space with a cluster mode selector (**Hashtags** and
  **Semantic**), popup `PostFilterMenuButton` (`Origin`, `Status`, `Date From/To`), sort direction toggle, and—when in
  **Semantic** mode—a `tune` popover (Similarity slider `0.05–0.60`, Min posts `2–5`, Reset), a concise info popover,
  and transparent background re-embedding of stale/missing post embeddings. Displays paginated circular
  `topic_cluster_card` bubbles; clicking a cluster opens its paginated posts modal where each post opens
  `ManagedPostModal`. Reactively reloads clusters and open cluster modals when storage or embedding settings change.
* **Config**: Single-column View ↔ Edit workspace with a `Ready` / `API Key Required` header status pill, installed
  `v{version}` label, **Local Models (Ollama)** and **API Keys** info popovers, and View-mode secret masking toggle;
  independent **AI Writer** and **AI Researcher** cards (presets for Google Gemini, OpenAI (ChatGPT), Anthropic
  (Claude), and **Ollama (Local)** with optional `Base URL`, plus custom `<provider>/<model>` entry, temperature, and
  max tokens), a **Drafting** card, a **Trends** card (`max_results`, **Freshness** preset selector including
  `Any time`, and area-colored / editable `[[trends.sources]]` rows with curated macro-area or custom category labels),
  collapsible **Advanced Settings** (*Embedding*, *Storage*, *Logging* — rotating log file path, max size MB, backup
  count), curated embedding presets that automatically re-embed stale posts in the background on model change, locked
  `Set via <ENV_VAR>` badges for environment overrides, atomic persistence (`config.toml` + `0o600` `secrets.toml`),
  busy-task guard blocking `storage.db_path` reloads mid-job, and selective live `AppContext` reload.
* **Dark / Light Theme & Notifications**: Opens in the low-contrast blue-grey dark palette by default (toggleable to
  light from the header button). Notifications stack non-invasively in the top-left corner below the header via
  `primitives.notify(...)` with a compact `×` dismiss button.
