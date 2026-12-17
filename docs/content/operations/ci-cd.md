---
title: CI/CD
sidebar_position: 1
---

`.github/workflows/ci-cd.yml` calls the shared Toolkit template. On every push and PR:

1. `build` installs the project and runs ruff, mypy and lint-imports, then builds the wheel.
2. `unit-tests` (`app/tests/unit`, no services) and `integration-tests` (`app/tests/integration`,
   against PostgreSQL 18) run in parallel.
3. Once both pass, `docker` builds the image and pushes it to
   `ghcr.io/shoaiblatif22/inventory-system:<commit sha>`. Runs on `main` also push `:latest`.

There is no approval step. Pull requests from forks build the image but can't push it.

## Docker image

The `Dockerfile` has two stages:

1. `builder` installs the app into a virtualenv (`/opt/venv`) and removes pip from it.
2. `production` copies only that virtualenv onto a fresh `python:3.13-slim`, with pip, setuptools and
   sudo removed (the build fails if any is still present), and runs as `user`, uid and gid 1000.

The entrypoint, `docker-entrypoint.sh`, refuses to start as root, so `docker run --user 0` or a
root `user:` setting fails instead of running the app with extra privileges. Overriding the
entrypoint skips that check, but the image still defaults to `user`. Compose builds the
`production` stage.
