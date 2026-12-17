from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.worker.consumers.service import Message, PermanentError
from app.worker.handlers.product_import import ProductImportHandler


def message(payload):
    return Message(message_id=uuid4(), organisation_id=uuid4(), attempt=1, payload=payload)


@pytest.mark.parametrize("payload", [{}, {"import_id": "nope"}, ["x"]])
def test_bad_payload_is_dead_lettered_without_touching_the_database(payload):
    connection = MagicMock()

    with pytest.raises(PermanentError):
        ProductImportHandler().handle(connection, message(payload))
    ProductImportHandler().on_failed(connection, message(payload), "bad")

    connection.execute.assert_not_called()
