"""Process one message exactly once per consumer, retrying or dead-lettering failures."""

import logging
import random
from collections.abc import Callable
from enum import Enum
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, Field, JsonValue
from sqlalchemy import Connection, Engine

from app.platform.observability import correlation_id
from app.worker import metrics
from app.worker.consumers.repository import InboxRepository

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 12
BASE_DELAY = 1.0  # seconds
MAX_DELAY = 3600.0  # 1 hour


class RetryableError(Exception):
    """A failure worth retrying, such as a timeout, HTTP 429 or 5xx."""

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class PermanentError(Exception):
    """A failure that retrying cannot fix, such as HTTP 400."""


class Message(BaseModel):
    message_id: UUID
    organisation_id: UUID
    attempt: int = Field(ge=1)
    payload: JsonValue
    correlation_id: UUID | None = None


class Handler(Protocol):
    """One consumer. `name` is its queue and its inbox consumer name."""

    name: str
    exchange: str
    routing_key: str

    def handle(self, connection: Connection, message: Message) -> None:
        """Do the work in the given shop-scoped transaction. Raise RetryableError or
        PermanentError on failure; any other exception is retried."""

    def on_failed(self, connection: Connection, message: Message, error: str) -> None:
        """Mark the job failed with the error. The message then goes to the dead-letter queue."""


class Outcome(Enum):
    DONE = "done"
    DUPLICATE = "duplicate"
    RETRY = "retry"
    DEAD_LETTER = "dead_letter"


def retry_delay(
    attempt: int, retry_after: float | None = None, *,
    rand: Callable[[], float] = random.random,
) -> float:
    """Exponential backoff with full jitter, capped at MAX_DELAY, never before Retry-After."""
    ceiling = min(MAX_DELAY, BASE_DELAY * 2.0 ** (attempt - 1))
    return max(rand() * ceiling, retry_after or 0.0)


class Consumer:
    def __init__(self, database: Engine, handler: Handler) -> None:
        self._database = database
        self._handler = handler

    def process(self, message: Message) -> Outcome:
        """Commit the outcome; the caller acknowledges only after this returns."""
        token = correlation_id.set(message.correlation_id)
        try:
            outcome = self._process(message)
            log.info("%s: %s %s (attempt %d)", self._handler.name, message.message_id,
                     outcome.value, message.attempt)
            return outcome
        finally:
            correlation_id.reset(token)

    def _process(self, message: Message) -> Outcome:
        try:
            with self._database.begin() as connection:
                if not self._claim(connection, message):
                    return Outcome.DUPLICATE
                self._handler.handle(connection, message)
            return Outcome.DONE
        except PermanentError as exc:
            return self._dead_letter(message, exc)
        except Exception as exc:  # noqa: BLE001  unknown failures are retried, then dead-lettered
            if message.attempt >= MAX_ATTEMPTS:
                return self._dead_letter(message, exc)
            return self._retry(message, exc)

    def _claim(self, connection: Connection, message: Message) -> bool:
        inbox = InboxRepository(connection)
        inbox.use_shop(message.organisation_id)
        return inbox.claim(self._handler.name, message.message_id, message.organisation_id)

    def _retry(self, message: Message, error: Exception) -> Outcome:
        delay = retry_delay(message.attempt, getattr(error, "retry_after", None))
        log.warning("%s: attempt %d of %s failed, retrying in %.1fs: %s", self._handler.name,
                    message.attempt, message.message_id, delay, error)
        with self._database.begin() as connection:
            if self._claim(connection, message):
                InboxRepository(connection).schedule_retry(
                    queue=self._handler.name, organisation_id=message.organisation_id,
                    payload=message.payload, correlation_id=message.correlation_id,
                    attempt=message.attempt + 1, delay=delay,
                )
        metrics.RETRIES.labels(self._handler.name).inc()
        return Outcome.RETRY

    def _dead_letter(self, message: Message, error: Exception) -> Outcome:
        log.error("%s: %s failed for good after attempt %d: %s", self._handler.name,
                  message.message_id, message.attempt, error)
        with self._database.begin() as connection:
            if self._claim(connection, message):
                self._handler.on_failed(connection, message, str(error))
        metrics.FAILURES.labels(self._handler.name).inc()
        return Outcome.DEAD_LETTER
