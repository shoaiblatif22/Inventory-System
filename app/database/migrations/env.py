"""Use the migration runner's database URL, not a runtime service login."""

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import load_settings

url = load_settings().require_database_url()

if context.is_offline_mode():
    context.configure(url=url, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
