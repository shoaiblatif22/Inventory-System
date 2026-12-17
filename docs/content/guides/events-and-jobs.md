---
title: Events and jobs (outbox)
sidebar_position: 2
---

Code that needs to announce an event or start a background job calls
`app.platform.outbox.add_to_outbox(connection, OutboxMessage(...))` on the request's shop
connection. The message is saved in `outbox` in the same transaction as the change, so a
rolled-back change sends nothing. `exchange` is `events` (topic exchange, publish/subscribe)
or `jobs` (direct exchange, one work queue per routing key). Set `available_at` to delay a
message.

The worker's relay checks for due rows every second. It locks them with
`FOR UPDATE SKIP LOCKED`, so several workers never send the same row, publishes with
publisher confirms, and sets `published_at` only after RabbitMQ confirms. If RabbitMQ is
down the rows stay unpublished (`publish_attempts` counts failures), the worker exits and
Compose restarts it, and the rows are sent once the broker is back. Delivery is at least
once: consumers deduplicate by the AMQP `message_id` using the `inbox` table. Each message
carries the shop in its `organisation_id` header.

Consumers declare quorum queues with `app.worker.relay.broker.declare_queue`. Their dead
letters go to the `dead-letter` exchange and queue, including messages that exceed
RabbitMQ's default limit of 20 redeliveries.
