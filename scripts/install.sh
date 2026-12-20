#!/bin/sh
# One-line installer for LinkedIn Post Studio (macOS / Linux).
# Installs uv if missing (it brings its own Python), then installs the app as an isolated tool.
#   curl -fsSL https://github.com/ADarko22/linkedin-post-studio/releases/latest/download/install.sh | sh
set -eu

# Override to test a local wheel or Git URL before publishing, e.g. LIPS_INSTALL_SPEC=./dist/<wheel>.whl
SPEC="${LIPS_INSTALL_SPEC:-linkedin-post-studio}"

if ! command -v uv >/dev/null 2>&1; then
  echo "Installing uv (Python package manager)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  # Make uv usable in this session; the uv installer updates shell profiles for future ones.
  export PATH="$HOME/.local/bin:$PATH"
fi

echo "Installing LinkedIn Post Studio ($SPEC)..."
uv tool install --upgrade --python 3.12 "$SPEC"

echo ""
echo "Done! Start the app with:  lips-gui"
echo "If the command is not found, open a new terminal (or run: uv tool update-shell)."
