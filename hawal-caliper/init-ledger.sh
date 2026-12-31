#!/bin/bash
# Initialise the ledger through the REST API, then shut the API down again.
#
# InitLedger creates the CBOS system wallet and is requireOrg1-gated, so the
# X-Org-ID: Org1 header is mandatory. Caliper talks to the peers directly via
# the Fabric Gateway, so the API is not needed during the benchmark itself --
# this script exists only to perform that one bootstrap call.
#
# Safe to re-run: InitLedger has an idempotency guard (returns nil if the CBOS
# wallet already exists).

set -e

API_DIR="$HOME/diaspora-project/api"
API_LOG="/tmp/diaspora-api.log"
API_PIDFILE="/tmp/diaspora-api.pid"

cleanup() {
  if [ -f "$API_PIDFILE" ]; then
    local pid
    pid="$(cat "$API_PIDFILE")"
    if kill -0 "$pid" 2>/dev/null; then
      echo "[init] stopping API (pid $pid)"
      kill "$pid" 2>/dev/null || true
      # go run spawns a child; kill the whole process group
      pkill -P "$pid" 2>/dev/null || true
      sleep 1
      kill -9 "$pid" 2>/dev/null || true
    fi
    rm -f "$API_PIDFILE"
  fi
  # belt and braces: anything still bound to 8080 from this script
  pkill -f 'diaspora-api' 2>/dev/null || true
}
trap cleanup EXIT

echo "[init] starting API from $API_DIR"
cd "$API_DIR"
go run main.go > "$API_LOG" 2>&1 &
echo $! > "$API_PIDFILE"

echo "[init] waiting for API on :8080 (up to 120s -- first run compiles)"
ready=0
for i in $(seq 1 120); do
  if curl -s -o /dev/null -m 2 "http://localhost:8080/tokens/supply" -H "X-Org-ID: Org1"; then
    ready=1
    echo "[init] API responding after ${i}s"
    break
  fi
  if ! kill -0 "$(cat "$API_PIDFILE")" 2>/dev/null; then
    echo "[init] ERROR: API process died. Log:" >&2
    tail -30 "$API_LOG" >&2
    exit 1
  fi
  sleep 1
done

if [ "$ready" -ne 1 ]; then
  echo "[init] ERROR: API did not become ready within 120s. Log:" >&2
  tail -30 "$API_LOG" >&2
  exit 1
fi

echo "[init] calling POST /ledger/init as Org1"
RESP="$(curl -s -X POST -H "X-Org-ID: Org1" http://localhost:8080/ledger/init)"
echo "[init] response: $RESP"

case "$RESP" in
  *error*)
    echo "[init] ERROR: ledger init reported an error" >&2
    exit 1
    ;;
esac

echo "[init] verifying CBOS wallet exists"
CBOS="$(curl -s -H "X-Org-ID: Org1" http://localhost:8080/wallets/CBOS_WALLET)"
echo "[init] CBOS_WALLET: $CBOS"

echo "[init] done -- API will now be stopped"
