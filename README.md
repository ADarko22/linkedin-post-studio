<div align="center">
  <img src="https://raw.githubusercontent.com/ADarko22/linkedin-post-studio/main/src/linkedin_post_studio/ui/gui/assets/logo.png" alt="LinkedIn Post Studio" width="72" />
  <h1>LinkedIn Post Studio</h1>
  <p>A local-first AI writing studio to draft LinkedIn posts in <strong>your own voice</strong>.</p>
</div>

---

[![PyPI version](https://img.shields.io/pypi/v/linkedin-post-studio)](https://pypi.org/project/linkedin-post-studio/)
[![Quality gate status](https://sonarcloud.io/api/project_badges/measure?project=ADarko22_linkedin-post-studio&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=ADarko22_linkedin-post-studio)

## What It Does

- **Writes in your voice**: Learns from your past LinkedIn posts (pasted by hand or imported from `Shares.csv`) so drafts sound like you, not generic AI.
- **Brings in fresh trends**: Researches recent coverage across curated news & industry sources (Business, Tech, Politics, Science, Sports, Culture) and lets you pick which synthesized Trend Briefs to include.
- **Stays 100% local**: Your archive, embeddings, drafts, and API keys live on your computer—nothing is ever published to LinkedIn automatically.

---

## Install & Launch

### One-Line Installer *(recommended — no Python required)*

Installs everything cleanly and creates a click-to-launch **LinkedIn Post Studio** desktop app/shortcut:

- **macOS (Apple Silicon M1+) / Linux (`x86_64`, `arm64`)**:
  ```bash
  curl -fsSL https://github.com/ADarko22/linkedin-post-studio/releases/latest/download/install.sh | sh
  ```
  Launch from **Applications** / Spotlight (macOS) or your application menu (Linux). *(Intel Macs are not currently supported due to upstream binary wheel availability.)*
- **Windows (64-bit, PowerShell)**:
  ```powershell
  irm https://github.com/ADarko22/linkedin-post-studio/releases/latest/download/install.ps1 | iex
  ```
  Launch from the **Start Menu**.

<details>
<summary>Alternative install options (Python 3.12 or 3.13) — launch with <code>lips-gui</code></summary>

- **`uv`**: `uv tool install --python 3.12 linkedin-post-studio`
- **`pipx`**: `pipx install linkedin-post-studio`
- **`pip`**: `pip install linkedin-post-studio` *(inside a Python 3.12/3.13 virtual environment)*

</details>

---

## 5-Minute First-Run Guide

1. **Launch the app** from your desktop shortcut (or run `lips-gui`). It opens in a standalone native window *(set `LIPS_BROWSER=1` to open in your web browser instead)*.
2. **Configure an AI provider**: Open **Config → Edit** and enter your **AI Writer** API key (Google Gemini, OpenAI, or Anthropic)—or choose **Ollama (Local)** with no API key. Configure **AI Researcher** too for Trends Research.
3. **Seed your voice**: Open **Posts** and click **Add Post** to paste 2–3 past posts, or **Import** to upload LinkedIn's `Shares.csv`. *(First embedding run downloads `BAAI/bge-base-en-v1.5`, ~440 MB.)*
4. **Draft & curate**: Enter an idea in **Draft**, click **Draft Context** to pick Voice examples, Knowledge references, and Trends briefs, then click **Generate**.
5. **Review & save**: Polish with Unicode Bold/Italic, click **Save**, and copy when ready to post on LinkedIn.

<details>
<summary>Using local models with Ollama (no API key required)</summary>

1. Install and start [Ollama](https://ollama.com/download) (`ollama serve`), then pull a model—e.g. `ollama pull llama3.2`.
2. In **Config → Edit**, set **Provider** to **Ollama (Local)** and pick or type your model (`llama3.2`, `qwen2.5:7b`, `gemma3:4b`, `mistral`, etc.).
3. Leave **Base URL** blank for `http://localhost:11434`, or enter a custom host URL.

</details>

*Prefer the command line? See the [CLI Reference (`lips`)](src/linkedin_post_studio/ui/cli/README.md).*

---

## Local-First & Privacy

- **Local SQLite archive**: Posts, embeddings, and drafts stay on your machine.
- **Isolated API keys**: Secrets live only in `secrets.toml` (`0o600`), never in `config.toml`.
- **No auto-posting**: Every output stays a local draft for human review.
- **Localhost only**: The studio binds strictly to `127.0.0.1`.

---

## Feedback & Developers

- **Bug reports & ideas**: Open an issue in [GitHub Issues](https://github.com/ADarko22/linkedin-post-studio/issues/new/choose) and include your version (shown in **Config** or `lips --version`).
- **Developers & contributors**: Architecture, logs & troubleshooting, environment variables, and local dev workflow live in the **[Developer & Architecture Guide](docs/DEVELOPER.md)**.
