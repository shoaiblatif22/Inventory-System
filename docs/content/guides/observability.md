---
title: Observability
sidebar_position: 4
---

- **Correlation IDs:** every API request gets the caller's `X-Correlation-ID` header (a
  UUID) or a new one, and returns it in the response. Messages that the request saves to
  the outbox carry it as the AMQP `correlation_id`, and the worker logs with it while
  processing them, so one ID links the API log, the message and the worker log.
- **Logs:** the API and the worker write JSON lines with `time`, `level`, `logger`,
  `message` and `correlation_id`.
- **Probes:** the API has `GET /health` (liveness) and `GET /ready` (checks PostgreSQL and,
  when `AMQP_URL` is set, RabbitMQ; 503 if either fails). The worker serves the same at
  <http://localhost:8001/health> (main loop alive) and `/ready` (loop alive, PostgreSQL and
  RabbitMQ reachable). Compose healthchecks use `/ready`.
- **Metrics:** <http://localhost:8001/metrics> in Prometheus format, refreshed every 15s:
  `inventory_queue_depth{queue}`, `inventory_dead_letter_queue_size`,
  `inventory_outbox_oldest_unpublished_age_seconds`, `inventory_consumer_retries_total`
  and `inventory_consumer_dead_letters_total` (by consumer).
