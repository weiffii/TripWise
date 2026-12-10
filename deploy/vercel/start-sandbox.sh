#!/usr/bin/env bash
set -euo pipefail

root=/vercel/sandbox/tripwise
exec 9>/tmp/tripwise-start.lock
flock -w 40 9

if ! sudo -n docker info >/dev/null 2>&1; then
  sudo -n bash -c 'nohup dockerd --iptables=false --bridge=none --ip-forward=false --ip-masq=false </dev/null >/tmp/tripwise-docker.log 2>&1 &'
  for _ in {1..30}; do
    if sudo -n docker info >/dev/null 2>&1; then
      break
    fi
    sleep 0.3
  done
  sudo -n docker info >/dev/null
fi

if [[ "${1:-}" == prepare ]]; then
  DOCKER_BUILDKIT=0 sudo -n --preserve-env=DOCKER_BUILDKIT docker build --network host \
    -f "$root/source/deploy/vercel/Dockerfile" -t tripwise-hobby "$root/source"
  exit
fi

if [[ "$(sudo -n docker inspect -f '{{.State.Running}}' tripwise-web 2>/dev/null || true)" != true ]]; then
  if sudo -n docker container inspect tripwise-web >/dev/null 2>&1; then
    sudo -n docker container rm tripwise-web >/dev/null
  fi
  sudo -n --preserve-env=TRIPWISE_VERCEL_ORIGIN_TOKEN,TRIPWISE_MAI_API_KEY,TRIPWISE_MAI_DEEPSEEK_MODEL,TRIPWISE_MAI_SILERO_MODEL,TRIPWISE_MAI_SILERO_VOICE \
    docker run -d --init --name tripwise-web --network host \
    --mount "type=bind,src=$root/graphs,dst=/graphs,readonly" \
    --mount "type=bind,src=$root/state,dst=/state" \
    --env TRIPWISE_VERCEL_ORIGIN_TOKEN --env TRIPWISE_MAI_API_KEY \
    --env TRIPWISE_MAI_DEEPSEEK_MODEL --env TRIPWISE_MAI_SILERO_MODEL \
    --env TRIPWISE_MAI_SILERO_VOICE tripwise-hobby >/dev/null
fi
