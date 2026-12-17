"""Deliver RabbitMQ messages to consumers and acknowledge them after the database commit."""

import json
import logging
from threading import Event
from typing import Any

from pika.adapters.blocking_connection import BlockingChannel
from pika.spec import Basic, BasicProperties
from pydantic import ValidationError

from app.worker.consumers.service import Consumer, Handler, Message, Outcome
from app.worker.relay.broker import declare_queue

log = logging.getLogger(__name__)

PREFETCH = 10


def parse(properties: BasicProperties, body: bytes) -> Message:
    headers: dict[str, Any] = properties.headers or {}
    return Message.model_validate({
        "message_id": properties.message_id,
        "organisation_id": headers.get("organisation_id"),
        "attempt": headers.get("x-attempt", 1),
        "payload": json.loads(body),
        "correlation_id": properties.correlation_id,
    })


def start(
    channel: BlockingChannel, consumer: Consumer, handler: Handler, stopping: Event,
) -> str:
    """Consume `handler`'s queue on `channel`. Once `stopping` is set, messages not yet started
    go back to the queue; the one being processed is finished and acknowledged first.
    Returns the consumer tag."""
    declare_queue(channel, handler.name, handler.exchange, handler.routing_key)
    channel.basic_qos(prefetch_count=PREFETCH)

    def on_message(
        ch: BlockingChannel, method: Basic.Deliver, properties: BasicProperties, body: bytes,
    ) -> None:
        tag = method.delivery_tag
        assert tag is not None  # always set on a delivery
        if stopping.is_set():
            ch.basic_nack(tag, requeue=True)
            return
        try:
            message = parse(properties, body)
        except (ValidationError, ValueError) as exc:
            log.error("%s: unreadable message dead-lettered: %s", handler.name, exc)
            ch.basic_nack(tag, requeue=False)
            return
        if consumer.process(message) is Outcome.DEAD_LETTER:
            ch.basic_nack(tag, requeue=False)
        else:
            ch.basic_ack(tag)

    return channel.basic_consume(handler.name, on_message)
