<div align="center">
  <img src="https://raw.githubusercontent.com/ADarko22/linkedin-post-studio/main/src/linkedin_post_studio/ui/gui/assets/logo.png" alt="LinkedIn Post Studio" width="72" />
  <h1>LinkedIn Post Studio</h1>
  <p>A local-first AI writing studio to draft LinkedIn posts in <strong>your own voice</strong>.</p>
  <p>
    <a href="https://sonarcloud.io/summary/new_code?id=ADarko22_linkedin-post-studio">
      <img src="https://sonarcloud.io/api/project_badges/quality_gate?project=ADarko22_linkedin-post-studio" alt="Quality gate" />
    </a>
    <a href="https://pypi.org/project/linkedin-post-studio/">
      <img src="https://img.shields.io/pypi/v/linkedin-post-studio" alt="PyPI version" />
    </a>
  </p>
</div>

---

## What It Does

- **Writes in your voice**: Learns from your past LinkedIn posts (pasted by hand or imported from `Shares.csv`) so
  drafts sound like you, not generic AI.
- **Brings in fresh trends**: Researches recent coverage across curated news & industry sources (Business, Tech,
  Politics, Science, Sports, Culture) and lets you pick which synthesized Trend Briefs to include.
- **Stays 100% local**: Your archive, embeddings, drafts, and API keys live on your computer—nothing is ever published
  to LinkedIn automatically.

---

## Install & Launch

### Recommended — One-Line Installer *(no Python or extra tools required)*

Installs everything cleanly and creates a **LinkedIn Post Studio** desktop app/shortcut so you can launch it with a
click (no terminal needed after install):

- **macOS / Linux**:
  ```bash
  curl -fsSL https://github.com/ADarko22/linkedin-post-studio/releases/latest/download/install.sh | sh
  ```
    - **macOS**: Open **LinkedIn Post Studio** from **Applications** or Spotlight.
    - **Linux**: Open **LinkedIn Post Studio** from your application menu.
- **Windows (PowerShell)**:
  ```powershell
  irm https://github.com/ADarko22/linkedin-post-studio/releases/latest/download/install.ps1 | iex
  ```
    - Open **LinkedIn Post Studio** from the Start Menu.

### Alternative Install Options *(Python 3.12 or 3.13)*

| Method           | Command                                                                                 | Launch     |
|------------------|-----------------------------------------------------------------------------------------|------------|
| **`pipx`**       | `pipx install linkedin-post-studio`                                                     | `lips-gui` |
| **`uv`**         | `uv tool install --python 3.12 linkedin-post-studio`                                    | `lips-gui` |
| **`pip` (venv)** | `python -m venv .venv && source .venv/bin/activate && pip install linkedin-post-studio` | `lips-gui` |

---

## 5-Minute First-Run Guide

1. **Launch the app** from your desktop shortcut (or run `lips-gui`). LinkedIn Post Studio opens in its own native
   desktop window *(closing the window shuts down the app cleanly; set `LIPS_BROWSER=1` if you prefer opening in your
   web browser)*.
2. **Configure an AI provider**: Click the setup banner (or open **Config → Edit**) and enter your **AI Writer** API key
   (Google Gemini, OpenAI, or Anthropic)—or choose **Ollama (Local)** to run models locally with no API key. Configure
   **AI Researcher** too if you want Trends Research.
3. **Seed your voice**: Open **Posts** and click **+ Add Post** to paste 2–3 of your past LinkedIn posts—or click
   **Import** to upload LinkedIn's `Shares.csv` export. *(First embedding use downloads the default
   `BAAI/bge-base-en-v1.5` model, ~440 MB.)*
4. **Draft & curate**: Open **Draft**, enter a rough idea, click **Draft Context** to pick Voice examples, Knowledge
   references, and Trends Research briefs, then click **Generate**.
5. **Review & save**: Polish with the Unicode Bold/Italic toolbar, click **Save** (choose **Draft** or **Published** and
   **AI Draft / AI Edit / Human**), and copy when ready to post on LinkedIn.

### Using Local Models (Ollama)

You can run LinkedIn Post Studio completely locally with [Ollama](https://ollama.com/download) (no API key required):

1. Install and start Ollama (`ollama serve`), then pull a model—for example:
   ```sh
   ollama pull llama3.2
   ```
2. In **Config → Edit**, set **Provider** to **Ollama (Local)** and pick or type your pulled model name (e.g. `llama3.2`,
   `qwen2.5:7b`, `gemma3:4b`, `mistral`).
3. Leave **Base URL** blank to use `http://localhost:11434`, or enter a custom Ollama host URL.

*Prefer the command line? See the [CLI Reference (`lips`)](src/linkedin_post_studio/ui/cli/README.md).*

---

## Local-First & Privacy

- **Local SQLite archive**: All posts, embeddings, and drafts stay on your machine.
- **Isolated API keys**: Secrets are stored only in `secrets.toml` (`0o600` permissions), never in `config.toml`.
- **No auto-posting**: Every output stays a local draft for your human review.
- **Localhost only**: The studio binds strictly to `127.0.0.1`.

---

## Feedback & Bug Reports

Found a bug or have an idea? Open an issue in
[GitHub Issues](https://github.com/ADarko22/linkedin-post-studio/issues/new/choose) and include your version (shown in
the GUI **Config** header or via `lips --version`).

### Logs & Troubleshooting

When launched from your desktop app/shortcut, LinkedIn Post Studio writes rotating logs to:
- **macOS**: `~/Library/Application Support/linkedin-post-studio/logs/lips-gui.log`
- **Linux**: `~/.local/share/linkedin-post-studio/logs/lips-gui.log`
- **Windows**: `%LOCALAPPDATA%\linkedin-post-studio\logs\lips-gui.log`

You can inspect or customize the log path, rotation size (default `2 MB`), and backup count under **Config → Advanced
Settings → Logging** (or run `lips-gui` from a terminal for live console output).

## For Developers & Contributors

Looking for the architecture, module-by-module design choices, environment variables, or local dev workflow?
See the **[Developer & Architecture Guide](docs/DEVELOPER.md)**.
