"""Migrate every module database. Each one keeps its own alembic_version table.

A revision defines `upgrade_<database>()` and `downgrade_<database>()` for each database in
DATABASES; `upgrade(engine_name)` below dispatches to them.
"""

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import load_settings

settings = load_settings()
DATABASES = {
    "catalogue": settings.require("catalogue_database_url"),
    "stock": settings.require("stock_database_url"),
}

for name, url in DATABASES.items():
    if context.is_offline_mode():
        context.configure(url=url, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations(engine_name=name)
    else:
        engine = create_engine(url, poolclass=pool.NullPool)
        with engine.connect() as connection:
            context.configure(connection=connection)
            with context.begin_transaction():
                context.run_migrations(engine_name=name)
