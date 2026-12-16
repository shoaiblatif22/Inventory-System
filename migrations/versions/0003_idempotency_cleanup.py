"""Give the worker a narrowly scoped operation to prune expired POST keys."""

from pathlib import Path

from alembic import op

revision = "0003_idempotency_cleanup"
down_revision = "0002_schema_v2"


def upgrade() -> None:
    ddl = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    context = op.get_context()
    if context.as_sql:
        context.impl.static_output(ddl)
    else:
        op.get_bind().exec_driver_sql(ddl, execution_options={"no_parameters": True})


def downgrade() -> None:
    op.execute("DROP FUNCTION public.prune_expired_idempotency_keys()")
