---
title: CI/CD
sidebar_position: 1
---

`.github/workflows/ci-cd.yml` calls the shared Toolkit template. On every push and PR:

1. `build` installs the project and runs ruff, mypy and lint-imports, then builds the wheel.
2. `unit-tests` (`app/tests/unit`, no services) and `integration-tests` (`app/tests/integration`,
   against PostgreSQL 18 and RabbitMQ 4) run in parallel.
3. Once both pass, `docker` builds the image and pushes it to
   `ghcr.io/shoaiblatif22/inventory-system:<commit sha>`. Runs on `main` also push `:latest`.

There is no approval step. Pull requests from forks build the image but can't push it.
