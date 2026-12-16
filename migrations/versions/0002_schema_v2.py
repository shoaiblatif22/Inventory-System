"""Replace the empty prototype catalogue with the multi-tenant v2 schema."""

from pathlib import Path

from alembic import op

revision = "0002_schema_v2"
down_revision = "0001_inventory"


def upgrade() -> None:
    # The prototype had no tenant information, so we cannot assign real rows to a shop.
    op.execute("LOCK TABLE inventory.products IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM inventory.products) THEN
                RAISE EXCEPTION 'Export and assign legacy inventory.products rows to a shop '
                                'before migrating to schema v2';
            END IF;
        END $$
    """)
    op.execute("DROP TABLE inventory.products")
    op.execute("DROP SCHEMA inventory")

    ddl = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    context = op.get_context()
    if context.as_sql:
        context.impl.static_output(ddl)
    else:
        # No parameters: psycopg can execute the SQL batch in Alembic's DDL transaction.
        op.get_bind().exec_driver_sql(ddl, execution_options={"no_parameters": True})


def downgrade() -> None:
    op.execute("""
        DROP TABLE public.accounting_sync_jobs, public.accounting_mappings,
            public.accounting_connections, public.inbox, public.outbox, public.idempotency_keys,
            public.stock_movements, public.stock_take_counts, public.stock_takes,
            public.sale_lines, public.sales, public.quick_keys, public.product_identifiers,
            public.products, public.organisations
    """)
    op.execute("DROP FUNCTION public.current_organisation_id()")
    # pg_trgm and cluster roles may already have existed, or be used by other objects.
    op.execute("CREATE SCHEMA inventory")
    op.execute("""
        CREATE TABLE inventory.products (
            sku text PRIMARY KEY CONSTRAINT products_sku_nonempty CHECK (sku <> ''),
            name text NOT NULL CONSTRAINT products_name_nonempty CHECK (name <> ''),
            quantity_on_hand bigint NOT NULL DEFAULT 0
                CONSTRAINT products_quantity_nonnegative CHECK (quantity_on_hand >= 0)
        )
    """)
    op.execute("GRANT USAGE ON SCHEMA inventory TO inventory_app, inventory_worker")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON inventory.products TO inventory_app")
    op.execute("GRANT SELECT ON inventory.products TO inventory_worker")
