---
title: CI/CD
sidebar_position: 1
---

`.github/workflows/ci-cd.yml` calls the shared Toolkit template (build, test, Docker build,
Docker push). Every push and PR is built and tested and its image is built. On `main` the
image push to `ghcr.io/shoaiblatif22/inventory-system` waits for a manual approval in the
`registry` environment (the run shows **Review deployments**).
