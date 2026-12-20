#!/bin/sh
# One-line installer for LinkedIn Post Studio (macOS / Linux).
# Installs uv if missing (it brings its own Python), installs the app as an isolated tool,
# and creates a click-to-launch desktop app/shortcut so no terminal is needed.
#   curl -fsSL https://github.com/ADarko22/linkedin-post-studio/releases/latest/download/install.sh | sh
set -eu

# Override to test a local checkout, wheel, or Git URL before publishing,
# e.g. LIPS_INSTALL_SPEC=. scripts/install.sh or LIPS_INSTALL_SPEC=./dist/<wheel>.whl scripts/install.sh
SPEC="${LIPS_INSTALL_SPEC:-linkedin-post-studio}"

if ! command -v uv >/dev/null 2>&1; then
  echo "Installing uv (Python package manager)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  # Make uv usable in this session; the uv installer updates shell profiles for future ones.
  export PATH="$HOME/.local/bin:$PATH"
fi

echo "Installing LinkedIn Post Studio ($SPEC)..."
# --reinstall-package forces re-installing our package even for a same-version local wheel
# without reinstalling heavy transitive dependencies (torch, sentence-transformers, crewai).
uv tool install --upgrade --reinstall-package linkedin-post-studio --python 3.12 "$SPEC"

TOOL_BIN_DIR="$(uv tool dir --bin 2>/dev/null || printf '%s' "$HOME/.local/bin")"
TOOL_BIN="$TOOL_BIN_DIR/lips-gui"
TOOL_PYTHON="$(uv tool dir)/linkedin-post-studio/bin/python"
ASSETS_DIR=""
if [ -x "$TOOL_PYTHON" ]; then
  ASSETS_DIR=$("$TOOL_PYTHON" -c "import pathlib, linkedin_post_studio.ui.gui as g; print(pathlib.Path(g.__file__).parent / 'assets')" 2>/dev/null || true)
fi

OS_NAME="$(uname -s)"
if [ "$OS_NAME" = "Darwin" ]; then
  if [ -w "/Applications" ]; then
    APP_ROOT="/Applications"
    rm -rf "$HOME/Applications/LinkedIn Post Studio.app"
  else
    APP_ROOT="$HOME/Applications"
  fi
  APP_DIR="$APP_ROOT/LinkedIn Post Studio.app"
  mkdir -p "$APP_DIR/Contents/MacOS" "$APP_DIR/Contents/Resources"
  APP_VERSION=""
  if [ -x "$TOOL_PYTHON" ]; then
    APP_VERSION=$("$TOOL_PYTHON" -c "import importlib.metadata as m; print(m.version('linkedin-post-studio'))" 2>/dev/null || true)
  fi
  APP_VERSION="${APP_VERSION:-0.0.0}"
  cat > "$APP_DIR/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>LinkedIn Post Studio</string>
  <key>CFBundleDisplayName</key>
  <string>LinkedIn Post Studio</string>
  <key>CFBundleIdentifier</key>
  <string>io.github.adarko22.linkedin-post-studio</string>
  <key>CFBundleShortVersionString</key>
  <string>$APP_VERSION</string>
  <key>CFBundleVersion</key>
  <string>$APP_VERSION</string>
  <key>CFBundleExecutable</key>
  <string>launch</string>
  <key>CFBundleIconFile</key>
  <string>app</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
</dict>
</plist>
PLIST
  cat > "$APP_DIR/Contents/MacOS/launch" <<EOF
#!/bin/sh
export PATH="$TOOL_BIN_DIR:\$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:\$PATH"
exec "$TOOL_BIN"
EOF
  chmod +x "$APP_DIR/Contents/MacOS/launch"
  if [ -n "$ASSETS_DIR" ] && [ -f "$ASSETS_DIR/app.icns" ]; then
    cp "$ASSETS_DIR/app.icns" "$APP_DIR/Contents/Resources/app.icns"
  fi
  touch "$APP_DIR"
  LSREGISTER="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
  if [ -x "$LSREGISTER" ]; then
    "$LSREGISTER" -f "$APP_DIR" >/dev/null 2>&1 || true
  fi
  echo ""
  echo "Done! Launch LinkedIn Post Studio from $APP_ROOT (or Spotlight), or run: lips-gui"
elif [ "$OS_NAME" = "Linux" ]; then
  DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  mkdir -p "$DESKTOP_DIR"
  ICON_LINE=""
  if [ -n "$ASSETS_DIR" ] && [ -f "$ASSETS_DIR/logo.png" ]; then
    ICON_LINE="Icon=$ASSETS_DIR/logo.png"
  fi
  cat > "$DESKTOP_DIR/linkedin-post-studio.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=LinkedIn Post Studio
Comment=Local-first AI studio for LinkedIn posts
Exec=$TOOL_BIN
$ICON_LINE
Terminal=false
Categories=Office;Utility;
EOF
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
  fi
  echo ""
  echo "Done! Launch LinkedIn Post Studio from your application menu, or run: lips-gui"
else
  echo ""
  echo "Done! Start the app with: lips-gui"
fi
echo "If 'lips-gui' is not found in a terminal, open a new terminal (or run: uv tool update-shell)."
