"""Static checks on each module database's Flyway migrations, without a database."""

import re
from pathlib import Path

import pytest

DATABASE = Path(__file__).resolve().parents[2] / "database"
MODULES = ("catalogue", "stock")
NAME = re.compile(r"^V(\d+)__[a-z0-9_]+\.sql$")


@pytest.mark.parametrize("module", MODULES)
def test_migrations_are_numbered_without_gaps(module):
    names = sorted(path.name for path in (DATABASE / module).glob("*.sql"))
    assert names, f"{module} has no migrations"
    assert all(NAME.match(name) for name in names), names
    assert sorted(int(NAME.match(name).group(1)) for name in names) == list(
        range(1, len(names) + 1)
    )


@pytest.mark.parametrize("module", MODULES)
def test_tables_have_row_level_security_and_the_app_role_can_use_them(module):
    sql = "\n".join(path.read_text() for path in sorted((DATABASE / module).glob("V*.sql")))
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "TO inventory_app" in sql
    assert "CREATE ROLE" not in sql  # roles are cluster-wide and come from init.sql


def test_modules_keep_their_own_tables():
    catalogue = (DATABASE / "catalogue" / "V1__baseline.sql").read_text()
    stock = (DATABASE / "stock" / "V1__baseline.sql").read_text()
    assert "CREATE TABLE public.products" in catalogue
    assert "stock_levels" not in catalogue
    assert "CREATE TABLE public.stock_levels" in stock
    assert "public.products" not in stock
