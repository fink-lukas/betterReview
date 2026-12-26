#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${PORT:-8765}"
HOST="${HOST:-127.0.0.1}"

if [[ ! -x "$ROOT/engines/stockfish/stockfish" ]]; then
  echo "[setup] Stockfish 19 not found — downloading..."
  python3 "$ROOT/scripts/download_stockfish.py"
fi

if [[ ! -f "$ROOT/data/openings/a.tsv" ]]; then
  echo "[setup] Downloading Lichess ECO openings..."
  python3 "$ROOT/scripts/download_openings.py"
fi

if [[ ! -f "$ROOT/frontend/dist/index.html" ]]; then
  echo "[build] Building frontend..."
  (cd "$ROOT/frontend" && npm run build)
fi

echo ""
echo "  Chess Game Review (local Stockfish 19)"
echo "  Open: http://${HOST}:${PORT}"
echo "  Press Ctrl+C to stop."
echo ""

cd "$ROOT/backend"
exec "$ROOT/backend/.venv/bin/uvicorn" app.main:app --host "$HOST" --port "$PORT"
