#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x "backend/.venv/bin/python" ]; then
  UV_BIN=""
  for candidate in "$(command -v uv 2>/dev/null || true)" "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" "/opt/homebrew/bin/uv" "/usr/local/bin/uv"; do
    if [ -n "$candidate" ] && [ -x "$candidate" ]; then
      UV_BIN="$candidate"
      break
    fi
  done

  if [ -z "$UV_BIN" ]; then
    echo "Installing uv package manager..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
    UV_BIN="$(command -v uv || echo "$HOME/.local/bin/uv")"
  fi

  if [ -x "$UV_BIN" ]; then
    echo "Creating Python 3.12 virtual environment with uv..."
    "$UV_BIN" --directory backend venv --python 3.12 .venv
    "$UV_BIN" --directory backend pip install -e .
  else
    echo "uv not found; falling back to system python3..."
    python3 -m venv backend/.venv
    backend/.venv/bin/python -m pip install --upgrade pip
    backend/.venv/bin/python -m pip install -e backend
  fi
fi

exec "backend/.venv/bin/python" run_local.py "$@"
