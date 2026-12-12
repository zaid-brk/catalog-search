#!/bin/sh
# Container entry point: start the engine privately, wait for it, then hand PID 1 to the gateway.
set -e
/app/bin/catalog-server /app/data/catalog.csidx 8081 2 &
engine=$!
for attempt in $(seq 1 150); do
  python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/health', timeout=1)" 2>/dev/null && break
  kill -0 "$engine" 2>/dev/null || { echo "C++ engine exited during startup" >&2; exit 1; }
  [ "$attempt" -lt 150 ] || { echo "C++ engine did not become ready" >&2; exit 1; }
  sleep 0.2
done
exec python -m catalog_search.api --manifest /app/data/manifest.json --engine-url http://127.0.0.1:8081 \
  --host 0.0.0.0 --port "${PORT:-10000}" --encoder-backend onnx --model-path /app/model
