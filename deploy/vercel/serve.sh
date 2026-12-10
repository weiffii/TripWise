#!/usr/bin/env bash
set -euo pipefail

children=()
cleanup() {
  if (("${#children[@]}")); then
    kill "${children[@]}" 2>/dev/null || true
    wait "${children[@]}" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

for profile in foot car; do
  test -s "/graphs/$profile/map.osrm.names"
done
test -n "${TRIPWISE_VERCEL_ORIGIN_TOKEN:-}"
test -d /state

osrm-routed --ip 127.0.0.1 --port 5001 --threads 1 --algorithm mld /graphs/foot/map.osrm &
children+=("$!")
osrm-routed --ip 127.0.0.1 --port 5002 --threads 1 --algorithm mld /graphs/car/map.osrm &
children+=("$!")

# Проверяем дорожную геометрию каждого профиля перед запуском API.
python - <<'PY'
import json
import time
from urllib.request import urlopen

for port in (5001, 5002):
    url = f"http://127.0.0.1:{port}/route/v1/driving/37.6200,55.7520;37.6240,55.7539?overview=full&geometries=geojson"
    deadline = time.monotonic() + 30
    while True:
        try:
            with urlopen(url, timeout=1) as response:
                route = json.load(response)
            if route["code"] == "Ok" and len(route["routes"][0]["geometry"]["coordinates"]) > 2:
                break
        except (OSError, ValueError, KeyError, IndexError):
            pass
        if time.monotonic() >= deadline:
            raise SystemExit(f"OSRM не готов: порт {port}")
        time.sleep(0.25)
PY

python -m uvicorn deploy.vercel.gateway:app --host 0.0.0.0 --port 8765 \
  --workers 1 --no-proxy-headers &
children+=("$!")
wait -n "${children[@]}"
