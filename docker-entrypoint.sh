#!/bin/sh
# Refuse to run as root. The image already runs as user (1000:1000); this stops
# `docker run --user 0` and a root `user:` setting in an orchestrator from starting the app.
if [ "$(id -u)" = "0" ]; then
    echo "Refusing to run as root: run this image as user 1000:1000." >&2
    exit 1
fi
exec "$@"
