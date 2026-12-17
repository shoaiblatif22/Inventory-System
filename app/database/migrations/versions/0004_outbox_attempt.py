"""Number each delivery attempt of an outbox message, for consumer retries."""

from pathlib import Path

from alembic import op

revision = "0004_outbox_attempt"
down_revision = "0003_idempotency_cleanup"


def upgrade() -> None:
    ddl = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    context = op.get_context()
    if context.as_sql:
        context.impl.static_output(ddl)
    else:
        op.get_bind().exec_driver_sql(ddl, execution_options={"no_parameters": True})


def downgrade() -> None:
    op.execute("ALTER TABLE public.outbox DROP COLUMN attempt")
