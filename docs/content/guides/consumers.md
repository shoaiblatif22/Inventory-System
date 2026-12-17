---
title: Consumers, retries and dead letters
sidebar_position: 3
---

A consumer is a class with `name` (its queue and inbox name), `exchange`, `routing_key`,
`handle(connection, message)` and `on_failed(connection, message, error)`. Register it in
`HANDLERS` in `app/worker/__main__.py`. For each message the worker:

- sets the shop from the message's `organisation_id` header, then records
  `(consumer, message_id)` in `inbox` and calls `handle` in one transaction. A duplicate
  delivery finds the inbox row and does nothing.
- acknowledges the message only after that commit, with a prefetch of 10. A crash before the
  ack means RabbitMQ redelivers it, and the inbox row makes it a no-op.
- on `RetryableError` (raise it for timeouts, 429 and 5xx; other exceptions count too)
  schedules a delayed outbox row straight to the consumer's queue. The delay is exponential
  backoff with full jitter (1s doubling, capped at 1 hour) and never sooner than the error's
  `retry_after`. The attempt number travels as the `x-attempt` header.
- on `PermanentError` (such as HTTP 400), or after 12 attempts, calls `on_failed` to mark the
  job failed with the error and rejects the message into the `dead-letter` queue.
- on SIGTERM finishes and acknowledges the current message; messages not yet started go
  back to the queue.

The first registered handler is `app.worker.handlers.product_import.ProductImportHandler`,
which runs CSV product imports from the `catalogue.product_import` job queue.
