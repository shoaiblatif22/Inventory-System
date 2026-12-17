import os
from pathlib import Path
from threading import Event
from unittest.mock import MagicMock, Mock

import pytest

from app.worker import __main__ as worker


@pytest.fixture(autouse=True)
def no_metrics(monkeypatch):
    monkeypatch.setattr(worker.metrics, "refresh", Mock())


def test_worker_health_requires_a_recent_heartbeat(tmp_path: Path):
    heartbeat = tmp_path / "heartbeat"
    assert not worker.is_healthy(heartbeat)
    heartbeat.touch()
    assert worker.is_healthy(heartbeat)
    os.utime(heartbeat, (0, 0))
    assert not worker.is_healthy(heartbeat)


def test_worker_marks_amqp_activity_and_cleans_up_on_shutdown(tmp_path: Path, monkeypatch):
    heartbeat = tmp_path / "heartbeat"
    stopping = Event()
    connection = Mock(is_open=True)
    connect = Mock(return_value=connection)
    monkeypatch.setattr(worker.pika, "BlockingConnection", connect)

    def process_data_events(*, time_limit: int) -> None:
        assert time_limit == 1
        if connection.process_data_events.call_count == 1:
            assert not worker.is_healthy(heartbeat)
        else:
            assert worker.is_healthy(heartbeat)
            stopping.set()

    connection.process_data_events.side_effect = process_data_events
    worker.run("amqp://localhost", heartbeat, stopping, database=MagicMock())

    connect.assert_called_once()
    assert connect.call_args.args[0].host == "localhost"
    assert connection.process_data_events.call_count == 2
    connection.close.assert_called_once_with()
    assert not worker.is_healthy(heartbeat)


def test_worker_clears_readiness_when_broker_connection_fails(tmp_path: Path, monkeypatch):
    heartbeat = tmp_path / "heartbeat"
    connection = Mock(is_open=False)
    connection.process_data_events.side_effect = [None, worker.pika.exceptions.AMQPError()]
    monkeypatch.setattr(worker.pika, "BlockingConnection", Mock(return_value=connection))

    with pytest.raises(worker.pika.exceptions.AMQPError):
        worker.run("amqp://localhost", heartbeat, Event(), database=MagicMock())

    assert not worker.is_healthy(heartbeat)


def test_worker_prunes_on_startup_and_once_per_utc_day(tmp_path: Path, monkeypatch):
    stopping = Event()
    connection = Mock(is_open=True)
    monkeypatch.setattr(worker.pika, "BlockingConnection", Mock(return_value=connection))
    day = Mock(side_effect=[10, 10, 11, 11])
    monkeypatch.setattr(worker, "_utc_day", day)
    relay = Mock()
    monkeypatch.setattr(worker, "OutboxRelay", Mock(return_value=relay))
    database = MagicMock()

    # Stop on the fourth event-loop iteration.
    def process_data_events(*, time_limit: int) -> None:
        if connection.process_data_events.call_count == 4:
            stopping.set()

    connection.process_data_events.side_effect = process_data_events
    worker.run("amqp://localhost", tmp_path / "heartbeat", stopping, database=database)

    assert relay.drain.call_count == 4
    assert database.begin.call_count == 2
    execute = database.begin.return_value.__enter__.return_value.execute
    assert [str(call.args[0]) for call in execute.call_args_list] == [
        "SELECT public.prune_expired_idempotency_keys()",
    ] * 2
