"""Relay outbox messages, run message consumers and nightly database maintenance."""

import argparse
import signal
import time
from collections.abc import Sequence
from functools import partial
from pathlib import Path
from threading import Event
from types import FrameType

import pika
from sqlalchemy import Engine, create_engine, text

from app.platform.observability import configure_logging
from app.platform.readiness import postgres_ready, rabbitmq_ready
from app.worker import metrics, probes
from app.worker.config import load_settings
from app.worker.consumers import broker as consumers
from app.worker.consumers.service import Consumer, Handler
from app.worker.handlers.product_import import ProductImportHandler
from app.worker.relay.broker import Publisher
from app.worker.relay.service import OutboxRelay

HEARTBEAT = Path("/tmp/inventory-worker.heartbeat")
HANDLERS: Sequence[Handler] = (ProductImportHandler(),)  # register consumers here
METRICS_INTERVAL = 15  # seconds


def prune_expired_keys(database: Engine) -> None:
    with database.begin() as connection:
        connection.execute(text("SELECT public.prune_expired_idempotency_keys()"))


def _utc_day() -> int:
    return int(time.time()) // 86400


def is_healthy(heartbeat: Path) -> bool:
    try:
        return time.time() - heartbeat.stat().st_mtime < 10
    except FileNotFoundError:
        return False


def run(
    url: str, heartbeat: Path, stopping: Event, *, database: Engine,
    handlers: Sequence[Handler] = HANDLERS,
) -> None:
    heartbeat.unlink(missing_ok=True)
    connection = pika.BlockingConnection(pika.URLParameters(url))
    try:
        relay = OutboxRelay(database, Publisher(connection.channel()))
        if handlers:
            channel = connection.channel()
            for handler in handlers:
                consumers.start(channel, Consumer(database, handler), handler, stopping)
        monitor = connection.channel()
        last_cleanup_day, last_metrics = None, 0.0
        while not stopping.is_set():
            connection.process_data_events(time_limit=1)
            relay.drain()
            if time.monotonic() - last_metrics >= METRICS_INTERVAL:
                metrics.refresh(monitor, database, [handler.name for handler in handlers])
                last_metrics = time.monotonic()
            today = _utc_day()
            if last_cleanup_day is None or today > last_cleanup_day:
                prune_expired_keys(database)
                last_cleanup_day = today
            heartbeat.touch()
    finally:
        heartbeat.unlink(missing_ok=True)
        if connection.is_open:
            connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check for a recent worker heartbeat")
    if parser.parse_args().check:
        return 0 if is_healthy(HEARTBEAT) else 1

    stopping = Event()

    def stop(_signum: int, _frame: FrameType | None) -> None:
        stopping.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    configure_logging()
    settings = load_settings()
    database = create_engine(
        settings.database_url, pool_pre_ping=True, connect_args={"connect_timeout": 2},
    )
    probes.serve(
        settings.probe_host, settings.probe_port,
        alive=partial(is_healthy, HEARTBEAT),
        ready=lambda: (is_healthy(HEARTBEAT) and postgres_ready(database)
                       and rabbitmq_ready(settings.amqp_url)),
    )
    try:
        run(settings.amqp_url, HEARTBEAT, stopping, database=database)
    finally:
        database.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
