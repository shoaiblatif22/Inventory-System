from io import StringIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

PYPROJECT = str(Path(__file__).resolve().parents[3] / "pyproject.toml")


def test_initial_migration_renders_postgres_schema(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://postgres@postgres/inventory")
    output = StringIO()
    command.upgrade(Config(toml_file=PYPROJECT, output_buffer=output), "head", sql=True)
    sql = output.getvalue()
    assert "CREATE SCHEMA inventory" in sql
    assert "CREATE TABLE inventory.products" in sql
    assert "CHECK (quantity_on_hand >= 0)" in sql
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON inventory.products TO inventory_app" in sql
    assert "GRANT SELECT ON inventory.products TO inventory_worker" in sql
    assert "CREATE TABLE public.organisations" in sql
    assert "CREATE POLICY outbox_relay ON public.outbox TO inventory_worker" in sql
    assert "CREATE FUNCTION public.prune_expired_idempotency_keys()" in sql
    assert "REVOKE ALL ON FUNCTION public.prune_expired_idempotency_keys() FROM PUBLIC" in sql
    assert (
        "GRANT EXECUTE ON FUNCTION public.prune_expired_idempotency_keys() TO inventory_worker"
        in sql
    )
    assert "CREATE ROLE" not in sql
    assert "ALTER ROLE" not in sql
    assert "ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY" in sql


def test_upgrade_at_head_renders_no_ddl(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://postgres@postgres/inventory")
    output = StringIO()
    cfg = Config(toml_file=PYPROJECT, output_buffer=output)
    head = ScriptDirectory.from_config(cfg).get_current_head()
    command.upgrade(cfg, f"{head}:head", sql=True)
    assert set(output.getvalue().split()) <= {"BEGIN;", "COMMIT;"}
