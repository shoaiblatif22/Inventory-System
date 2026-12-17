"""Compose readiness probe: both module databases are reachable and migrated."""

from sqlalchemy import create_engine, text

from app.config import Database, load_settings

CHECKS: dict[Database, str] = {
    "catalogue_database_url": "SELECT sku FROM public.products LIMIT 0",
    "stock_database_url": "SELECT sku FROM public.stock_levels LIMIT 0",
}


def check_database(url: str, query: str) -> None:
    engine = create_engine(url, connect_args={"connect_timeout": 2})
    try:
        with engine.connect() as connection:
            connection.execute(text(query))
    finally:
        engine.dispose()


if __name__ == "__main__":
    settings = load_settings()
    for database, query in CHECKS.items():
        check_database(settings.require(database), query)
