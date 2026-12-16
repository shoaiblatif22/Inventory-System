# Inventory System

Inventory management API for small and medium businesses.

## Get started

Development and CI use Python 3.13. The stack is FastAPI, Pydantic v2 and
SQLAlchemy 2; the current inventory store is in-memory and does not require a
database.

```sh
python -m pip install -e '.[dev]'
uvicorn app.main:app --reload
```

`GET /health` returns HTTP 200 with `{"status":"ok"}` when the API process is
responding. It does not check storage readiness. Interactive OpenAPI docs are
at `/docs` and the OpenAPI schema is at `/openapi.json`.

## Repository layout

- `app/platform/`: shared infrastructure, including the health endpoint.
- `app/modules/`: `catalogue`, `stock`, `till`, `stocktake`, `manual_entry`, and
  `integrations` feature packages.
- `app/main.py`: FastAPI entry point and HTTP composition.
- `worker/`: background worker entry points as needed.
- `migrations/`: Alembic migrations when database storage is introduced.
- `tests/`: unit and integration tests.

Use `app.modules.<feature>.service` to call another feature. Do not re-export
internals from a package initializer. Only stock may write `stock_movements`
and `quantity_on_hand`; use the stock service for changes, including initial
balances. See [ADR 0001](docs/adr/0001-modular-monolith.md) for the rationale and
criteria for revisiting the architecture.

## Checks

```sh
ruff check .
mypy
lint-imports
pytest
```

CI runs Ruff, mypy, and import-linter directly. The unit-test step also checks
the import contracts against temporary copies: a till import of `stock.service`
passes, while a till import of `stock._inventory` fails. To reproduce the latter
on a throwaway branch, add `from app.modules.stock import _inventory` to a new
Python file under `app/modules/till/` and run `lint-imports` or `pytest tests/unit`.
