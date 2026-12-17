---
title: Observability
sidebar_position: 4
---

- **Correlation IDs:** every API request gets the caller's `X-Correlation-ID` header (a
  UUID) or a new one, logs with it and returns it in the response.
- **Logs:** the API writes JSON lines with `time`, `level`, `logger`, `message` and
  `correlation_id`.
- **Probes:** `GET /health` (liveness) and `GET /ready`, which checks the catalogue and stock
  databases and returns 503 if either is unreachable. The Compose healthcheck uses `/ready`.
