from io import StringIO
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

PYPROJECT = str(Path(__file__).resolve().parents[3] / "pyproject.toml")


@pytest.fixture(autouse=True)
def database_urls(monkeypatch):
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", "postgresql+psycopg://postgres@postgres/catalogue")
    monkeypatch.setenv("STOCK_DATABASE_URL", "postgresql+psycopg://postgres@postgres/stock")


def test_baseline_renders_one_schema_per_module_database():
    output = StringIO()
    command.upgrade(Config(toml_file=PYPROJECT, output_buffer=output), "head", sql=True)
    sql = output.getvalue()
    catalogue, stock = sql.split("CREATE TABLE alembic_version")[1:]
    assert "CREATE TABLE public.products" in catalogue
    assert "CREATE TABLE public.product_identifiers" in catalogue
    assert "CREATE TABLE public.product_imports" in catalogue
    assert "stock_levels" not in catalogue
    assert "CREATE TABLE public.stock_levels" in stock
    assert "public.products" not in stock
    for module in (catalogue, stock):
        assert "ENABLE ROW LEVEL SECURITY" in module
        assert "TO inventory_app" in module
    assert "CREATE ROLE" not in sql
    for removed in ("outbox", "inbox", "idempotency", "inventory_worker"):
        assert removed not in sql


def test_upgrade_at_head_renders_no_ddl():
    output = StringIO()
    cfg = Config(toml_file=PYPROJECT, output_buffer=output)
    head = ScriptDirectory.from_config(cfg).get_current_head()
    command.upgrade(cfg, f"{head}:head", sql=True)
    assert set(output.getvalue().split()) <= {"BEGIN;", "COMMIT;"}
