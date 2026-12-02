#!/usr/bin/env bash
# Exercise every API endpoint against a running stack.
#   ./scripts/demo.sh [file ...]      (defaults to a small generated CSV)
set -euo pipefail

cd "$(dirname "$0")/.."
API="${API:-http://localhost:8000/api}"
API_KEY="${API_KEY:-$(grep -E '^API_KEY=' .env | cut -d= -f2- | tr -d '\r')}"
AUTH=(-H "X-API-Key: ${API_KEY}")
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

call() { # title, curl arguments...
  echo
  echo "=== $1"
  shift
  : >"$WORK/body"
  local status
  status="$(curl -sS -o "$WORK/body" -w '%{http_code}' "$@")"
  head -c 600 "$WORK/body" | tr -d '\000'
  echo
  echo "[HTTP $status]"
}

first() { # first value of a JSON string key on standard input
  grep -o "\"$1\":\"[^\"]*\"" | head -n 1 | cut -d'"' -f4
}

if [ "$#" -eq 0 ]; then
  printf '%s\n' \
    'Invoice No,Invoice Date,Supplier,Customer,Description,Quantity,Unit Price,Amount,Subtotal,Tax,Total,Currency' \
    "DEMO-$(date +%s),2026-03-14,Demo Supplier Ltd,Demo Customer,Paper,2,10.00,20.00,20.00,2.00,22.00,USD" \
    >"$WORK/demo.csv"
  set -- "$WORK/demo.csv"
fi

FORM=()
for file in "$@"; do FORM+=(-F "files=@${file}"); done

call "GET /health" "$API/health"
call "GET /documents without a key (expect 401)" "$API/documents"

echo
echo "=== POST /documents"
UPLOAD="$(curl -sS "${AUTH[@]}" "${FORM[@]}" "$API/documents")"
echo "$UPLOAD"
BATCH="$(echo "$UPLOAD" | first batch_id)"
DOCUMENT="$(echo "$UPLOAD" | first id)"

echo
echo "=== waiting for batch $BATCH"
for _ in $(seq 1 150); do
  STATE="$(curl -sS "${AUTH[@]}" "$API/batches/$BATCH")"
  case "$STATE" in *'"done":true'*) break ;; esac
  sleep 2
done

call "GET /batches/{id}" "${AUTH[@]}" "$API/batches/$BATCH"
call "GET /documents" "${AUTH[@]}" "$API/documents?size=3"
call "GET /documents/{id}" "${AUTH[@]}" "$API/documents/$DOCUMENT"
call "GET /documents/{id}/result" "${AUTH[@]}" "$API/documents/$DOCUMENT/result"
call "GET /documents/{id}/text" "${AUTH[@]}" "$API/documents/$DOCUMENT/text?size=1"
call "GET /documents/{id}/file" "${AUTH[@]}" "$API/documents/$DOCUMENT/file"
call "PATCH /documents/{id}/result" "${AUTH[@]}" -X PATCH -H 'Content-Type: application/json' \
  -d '{"customer_name": "Corrected Customer"}' "$API/documents/$DOCUMENT/result?invoice_index=1"
call "GET /search (keyword)" "${AUTH[@]}" "$API/search?q=paper&mode=keyword&limit=2"
call "GET /search (semantic)" "${AUTH[@]}" "$API/search?q=office+stationery&mode=semantic&limit=2"
call "GET /search (hybrid)" "${AUTH[@]}" "$API/search?q=paper&mode=hybrid&limit=2"
call "POST /documents/{id}/reprocess" "${AUTH[@]}" -X POST "$API/documents/$DOCUMENT/reprocess"
call "POST /jobs/reprocess-failed" "${AUTH[@]}" -X POST "$API/jobs/reprocess-failed"
