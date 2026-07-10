#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

echo "[1/5] killing anything on port 8000"
lsof -ti tcp:8000 | xargs kill -9 2>/dev/null || true
pkill -f "uvicorn escrow.main" 2>/dev/null || true
sleep 0.5

echo "[2/5] fresh DB"
rm -f escrow.db

echo "[3/5] starting server"
PYTHONPATH=src nohup .venv/bin/uvicorn escrow.main:app --port 8000 --log-level warning \
  > /tmp/escrow-server.log 2>&1 &
UVICORN_PID=$!
echo "  pid=$UVICORN_PID  logs=/tmp/escrow-server.log"

echo "[4/5] waiting for /health"
for _ in {1..40}; do
  if curl -s -f http://127.0.0.1:8000/health >/dev/null; then
    echo "  server up"
    break
  fi
  sleep 0.3
done

echo "[5/5] verifying init_db ran (tables should exist)"
TABLES=$(sqlite3 escrow.db ".tables" 2>&1 | tr -s ' ')
echo "  tables: $TABLES"
if [[ "$TABLES" != *"agents"* ]]; then
  echo "ERROR: init_db did NOT run. Check /tmp/escrow-server.log"
  exit 1
fi

echo
echo "READY. Now run:"
echo "  .venv/bin/python demo/run_demo.py"
