"""Catalogue and stock baselines: one database per module."""

from pathlib import Path

from alembic import op

revision = "0001_baseline"
down_revision = None

DDL = Path(__file__).resolve().parents[2]


def _run(path: Path) -> None:
    ddl = path.read_text(encoding="utf-8")
    context = op.get_context()
    if context.as_sql:
        context.impl.static_output(ddl)
    else:
        # No parameters: psycopg can execute the SQL batch in Alembic's DDL transaction.
        op.get_bind().exec_driver_sql(ddl, execution_options={"no_parameters": True})


def upgrade(engine_name: str) -> None:
    _run(DDL / engine_name / "0001_baseline.sql")


def downgrade(engine_name: str) -> None:
    tables = {
        "catalogue": "public.product_imports, public.product_identifiers, public.products, "
                     "public.organisations",
        "stock": "public.stock_levels",
    }[engine_name]
    op.execute(f"DROP TABLE {tables}")
    op.execute("DROP FUNCTION public.current_organisation_id()")
