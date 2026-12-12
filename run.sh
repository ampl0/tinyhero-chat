#!/usr/bin/env bash
# TinyHero — one-click start (macOS / Linux / Termux)
cd "$(dirname "$0")"
PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then
  echo "TinyHero needs Python 3. Install it first:"
  echo "  macOS:  brew install python3   (or python.org installer)"
  echo "  Debian/Ubuntu: sudo apt install python3"
  echo "  Android: install Termux, then: pkg install python"
  exit 1
fi
exec "$PY" server.py "$@"
