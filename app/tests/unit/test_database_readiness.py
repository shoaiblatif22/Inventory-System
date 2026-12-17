from unittest.mock import MagicMock, Mock

import pytest

from app.platform import database


@pytest.mark.parametrize("database_ready", [True, False])
def test_database_probe_checks_schema_and_releases_connection(monkeypatch, database_ready):
    engine = MagicMock()
    connect = Mock(return_value=engine)
    monkeypatch.setattr(database, "create_engine", connect)
    connection = engine.connect.return_value.__enter__.return_value
    url = "postgresql+psycopg://inventory_api@postgres/catalogue"

    if database_ready:
        database.check_database(url, "SELECT sku FROM public.products LIMIT 0")
    else:
        connection.execute.side_effect = RuntimeError("schema not migrated")
        with pytest.raises(RuntimeError, match="schema not migrated"):
            database.check_database(url, "SELECT sku FROM public.products LIMIT 0")

    connect.assert_called_once_with(url, connect_args={"connect_timeout": 2})
    assert "FROM public.products" in str(connection.execute.call_args.args[0])
    engine.connect.return_value.__exit__.assert_called_once()
    engine.dispose.assert_called_once_with()
