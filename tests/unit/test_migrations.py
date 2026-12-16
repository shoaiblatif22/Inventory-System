from io import StringIO
from pathlib import Path

from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[2]


def test_initial_migration_renders_postgres_schema(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://postgres@postgres/inventory")
    output = StringIO()
    command.upgrade(Config(str(ROOT / "alembic.ini"), output_buffer=output), "head", sql=True)
    sql = output.getvalue()
    assert "CREATE SCHEMA inventory" in sql
    assert "CREATE TABLE inventory.products" in sql
    assert "CHECK (quantity_on_hand >= 0)" in sql
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON inventory.products TO inventory_app" in sql
    assert "GRANT SELECT ON inventory.products TO inventory_worker" in sql
