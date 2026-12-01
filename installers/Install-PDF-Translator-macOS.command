#!/usr/bin/env bash
set -euo pipefail

echo "============================================================"
echo "  Layout-Preserving PDF Translator - macOS Installer"
echo "============================================================"
echo

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR=""

if [ -f "$SCRIPT_DIR/backend/pyproject.toml" ]; then
  APP_DIR="$SCRIPT_DIR"
elif [ -f "$SCRIPT_DIR/../backend/pyproject.toml" ]; then
  APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
fi

if [ -z "$APP_DIR" ]; then
  BASE_DIR="$HOME/Applications/LayoutPDFTranslator"
  APP_DIR="$BASE_DIR/app"
  echo "[1/5] Downloading application from GitHub to $APP_DIR..."
  mkdir -p "$BASE_DIR"
  TMP_ZIP="$(mktemp /tmp/pdf-translator.XXXXXX.zip)"
  TMP_EXT="$(mktemp -d /tmp/pdf-translator-ext.XXXXXX)"
  curl -fsSL "https://github.com/hieu1498nd-ux/layout-preserving-pdf-translator/archive/refs/heads/main.zip" -o "$TMP_ZIP"
  ditto -xk "$TMP_ZIP" "$TMP_EXT"
  INNER_DIR="$(find "$TMP_EXT" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
  rm -rf "$APP_DIR"
  mv "$INNER_DIR" "$APP_DIR"
  rm -rf "$TMP_ZIP" "$TMP_EXT"
else
  echo "[1/5] Using application directory: $APP_DIR"
fi

cd "$APP_DIR"
chmod +x "$APP_DIR/start_mac.command" || true

echo "[2/5] Checking uv package manager..."
UV_BIN=""
for candidate in "$(command -v uv 2>/dev/null || true)" "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" "/opt/homebrew/bin/uv" "/usr/local/bin/uv"; do
  if [ -n "$candidate" ] && [ -x "$candidate" ]; then
    UV_BIN="$candidate"
    break
  fi
done

if [ -z "$UV_BIN" ]; then
  echo "Installing uv automatically..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
  UV_BIN="$(command -v uv || echo "$HOME/.local/bin/uv")"
fi

if [ ! -x "$UV_BIN" ]; then
  echo "ERROR: Could not locate or install uv."
  exit 1
fi
echo "Using uv: $UV_BIN"

echo "[3/5] Installing Python 3.12 and dependencies..."
if [ ! -x "$APP_DIR/backend/.venv/bin/python" ]; then
  "$UV_BIN" --directory "$APP_DIR/backend" venv --python 3.12 .venv
fi
"$UV_BIN" --directory "$APP_DIR/backend" pip install -e .

echo "[4/5] Verifying runtime packages..."
"$APP_DIR/backend/.venv/bin/python" -c "import pymupdf, argostranslate, rapidocr_onnxruntime, fastapi; print('Environment verified!')"

echo "[5/5] Creating Desktop app launcher..."
DESKTOP_APP="$HOME/Desktop/Layout PDF Translator.app"
rm -rf "$DESKTOP_APP"
mkdir -p "$DESKTOP_APP/Contents/MacOS"

cat > "$DESKTOP_APP/Contents/Info.plist" << 'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key>
  <string>launch</string>
  <key>CFBundleIdentifier</key>
  <string>local.pdf.translator</string>
  <key>CFBundleName</key>
  <string>Layout PDF Translator</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleVersion</key>
  <string>0.3.0</string>
</dict>
</plist>
PLIST

cat > "$DESKTOP_APP/Contents/MacOS/launch" << LAUNCHER
#!/usr/bin/env bash
osascript -e 'tell application "Terminal" to do script "cd \"$APP_DIR\" && ./start_mac.command"'
osascript -e 'tell application "Terminal" to activate'
LAUNCHER
chmod +x "$DESKTOP_APP/Contents/MacOS/launch"

echo
echo "Installation complete! Launching Layout-Preserving PDF Translator..."
echo "You can reopen it anytime from: $DESKTOP_APP"
echo
exec "$APP_DIR/start_mac.command"
