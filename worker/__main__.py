"""Run the background process and maintain its RabbitMQ connection."""

import argparse
import os
import signal
import time
from pathlib import Path
from threading import Event
from types import FrameType

import pika

HEARTBEAT = Path("/tmp/inventory-worker.heartbeat")


def is_healthy(heartbeat: Path) -> bool:
    try:
        return time.time() - heartbeat.stat().st_mtime < 10
    except FileNotFoundError:
        return False


def run(url: str, heartbeat: Path, stopping: Event) -> None:
    heartbeat.unlink(missing_ok=True)
    connection = pika.BlockingConnection(pika.URLParameters(url))
    try:
        # No job handlers yet. Pump the AMQP connection so broker heartbeats are handled.
        while not stopping.is_set():
            connection.process_data_events(time_limit=1)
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
    run(os.environ["AMQP_URL"], HEARTBEAT, stopping)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
