"""Create the inventory schema and its initial product table."""

import sqlalchemy as sa
from alembic import op

revision = "0001_inventory"
down_revision = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA inventory")
    op.create_table(
        "products",
        sa.Column("sku", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("quantity_on_hand", sa.BigInteger(), nullable=False, server_default="0"),
        sa.CheckConstraint("sku <> ''", name="products_sku_nonempty"),
        sa.CheckConstraint("name <> ''", name="products_name_nonempty"),
        sa.CheckConstraint("quantity_on_hand >= 0", name="products_quantity_nonnegative"),
        schema="inventory",
    )
    op.execute("GRANT USAGE ON SCHEMA inventory TO inventory_app, inventory_worker")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON inventory.products TO inventory_app")
    op.execute("GRANT SELECT ON inventory.products TO inventory_worker")


def downgrade() -> None:
    op.drop_table("products", schema="inventory")
    op.execute("DROP SCHEMA inventory")
