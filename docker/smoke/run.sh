#!/bin/sh
set -eu

dockerd-entrypoint.sh dockerd --host=unix:///var/run/docker.sock >/tmp/dockerd.log 2>&1 &
daemon=$!
for attempt in $(seq 1 30); do
    if docker info >/dev/null 2>&1; then
        exec python3 -m pytest -q -s -p no:cacheprovider tests/integration/test_compose.py
    fi
    if ! kill -0 "$daemon" 2>/dev/null; then
        break
    fi
    sleep 1
done
cat /tmp/dockerd.log >&2
exit 1
