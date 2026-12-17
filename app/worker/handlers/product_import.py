"""Runs queued CSV product imports (issue #25)."""

from uuid import UUID

from sqlalchemy import Connection

from app.modules.catalogue.repository import IMPORT_JOB, ImportRepository
from app.modules.catalogue.service import ImportService
from app.worker.consumers.service import Message, PermanentError
from app.worker.relay.broker import JOBS


class ProductImportHandler:
    name = "catalogue.product_import"
    exchange = JOBS
    routing_key = IMPORT_JOB

    def handle(self, connection: Connection, message: Message) -> None:
        import_id = _import_id(message)
        if import_id is None:
            raise PermanentError(f"Bad import job payload: {message.payload!r}")
        ImportService(ImportRepository(connection)).run(import_id)

    def on_failed(self, connection: Connection, message: Message, error: str) -> None:
        import_id = _import_id(message)
        if import_id is not None:
            ImportService(ImportRepository(connection)).fail(import_id, error)


def _import_id(message: Message) -> UUID | None:
    payload = message.payload
    if not isinstance(payload, dict):
        return None
    try:
        return UUID(str(payload.get("import_id")))
    except ValueError:
        return None
