"""Compose readiness probe for the service's PostgreSQL login and schema."""

import os

from sqlalchemy import create_engine, text


def check_database(url: str) -> None:
    engine = create_engine(url, connect_args={"connect_timeout": 2})
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT sku FROM inventory.products LIMIT 0"))
    finally:
        engine.dispose()


if __name__ == "__main__":
    check_database(os.environ["DATABASE_URL"])
