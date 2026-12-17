from threading import Event
from unittest.mock import Mock
from uuid import uuid4

import pika
import pytest

from app.worker.consumers import broker
from app.worker.consumers.service import MAX_DELAY, Outcome, retry_delay


@pytest.mark.parametrize("attempt", range(1, 13))
@pytest.mark.parametrize("rand", [0.0, 0.5, 0.999999])
def test_backoff_stays_within_its_bounds(attempt, rand):
    delay = retry_delay(attempt, rand=lambda: rand)
    assert 0 <= delay <= min(MAX_DELAY, 2 ** (attempt - 1))


def test_backoff_is_capped_at_one_hour_but_never_before_retry_after():
    assert retry_delay(12, rand=lambda: 0.999999) <= 3600
    assert retry_delay(1, 30, rand=lambda: 0.0) == 30
    assert retry_delay(12, 7200, rand=lambda: 0.999999) == 7200


def delivery(**headers):
    properties = pika.BasicProperties(
        message_id=str(uuid4()), headers={"organisation_id": str(uuid4()), **headers},
    )
    return Mock(delivery_tag=7), properties, b'{"job_id": "1"}'


def started(outcome=Outcome.DONE):
    channel, consumer, stopping = Mock(), Mock(), Event()
    consumer.process.return_value = outcome
    handler = Mock(exchange="jobs", routing_key="demo")
    handler.name = "demo"
    broker.start(channel, consumer, handler, stopping)
    channel.basic_qos.assert_called_once_with(prefetch_count=10)
    on_message = channel.basic_consume.call_args.args[1]
    return channel, consumer, stopping, on_message


def test_message_is_acknowledged_after_processing():
    channel, consumer, _, on_message = started()
    on_message(channel, *delivery(**{"x-attempt": 3}))
    assert consumer.process.call_args.args[0].attempt == 3
    channel.basic_ack.assert_called_once_with(7)


def test_failed_message_is_dead_lettered():
    channel, _, _, on_message = started(Outcome.DEAD_LETTER)
    on_message(channel, *delivery())
    channel.basic_nack.assert_called_once_with(7, requeue=False)


def test_message_without_a_shop_is_dead_lettered_unprocessed():
    channel, consumer, _, on_message = started()
    method, properties, body = delivery()
    properties.headers = {}
    on_message(channel, method, properties, body)
    consumer.process.assert_not_called()
    channel.basic_nack.assert_called_once_with(7, requeue=False)


def test_shutdown_finishes_the_current_message_and_returns_the_rest():
    channel, consumer, stopping, on_message = started()
    consumer.process.side_effect = lambda _: (stopping.set(), Outcome.DONE)[1]  # SIGTERM mid-job
    on_message(channel, *delivery())
    on_message(channel, *delivery())
    assert consumer.process.call_count == 1
    channel.basic_ack.assert_called_once_with(7)
    channel.basic_nack.assert_called_once_with(7, requeue=True)
