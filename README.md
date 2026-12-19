# Inventory System

Inventory management API for small and medium businesses: one FastAPI app on PostgreSQL 18,
with a separate database for each module (catalogue and stock).

**Documentation:** <https://shoaiblatif22.github.io/Inventory-System/>. The Docusaurus site,
pages included, is in [`docs/`](docs/).

## Quick start

```sh
docker compose up --wait --wait-timeout 120
curl --fail http://localhost:8000/health
```

The API is at <http://localhost:8000> (OpenAPI docs at `/docs`) and the back office at
<http://localhost:8000/back-office/products>. See [Run locally](docs/content/getting-started/local-stack.md) and
[Tests and checks](docs/content/getting-started/tests-and-checks.md).

## Dev container

`.devcontainer/` builds a Python 3.14 (`python:3.14-slim-trixie`) development container with
git, the PostgreSQL client and Docker access for Compose. Open the folder in VS Code and pick
**Reopen in Container**; it installs the app with its dev tools into a container-only virtualenv
(`/home/vscode/.venv`), so `pytest`, `ruff check .`, `mypy` and `lint-imports` work straight away.

After `.devcontainer/` changes, run **Dev Containers: Rebuild Container**; use **Rebuild Without
Cache** to pull the newest base image too. To rebuild the Compose stack on the latest images, see
[Rebuild with the latest images](docs/content/getting-started/local-stack.md#rebuild-with-the-latest-images).

## Layout

- `app/`: the API, its modules (`app/modules/catalogue`, `app/modules/stock`), unit and
  integration tests, and all database code (each module's DDL, migrations, role scripts,
  seed data).
- `ui/`: the back office pages (Jinja + HTMX).
- `docs/`: the documentation site.

See [Repository layout](docs/content/architecture/repository-layout.md).

## Edit the documentation

Add or change Markdown in `docs/content/`; the sidebar follows the folders. To preview:

```sh
cd docs
npm ci
npm start
```

CI builds the site on every pull request (broken links fail the build) and publishes it to
GitHub Pages from `main`.

AI was used for creating this project. 
