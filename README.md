# Inventory System

Inventory management API for small and medium businesses: a FastAPI service and a background
worker on PostgreSQL 18 and RabbitMQ.

**Documentation:** <https://shoaiblatif22.github.io/Inventory-System/>. The Docusaurus site,
pages included, is in [`docs/`](docs/).

## Quick start

```sh
docker compose up --wait --wait-timeout 120
curl --fail http://localhost:8000/health
```

The API is at <http://localhost:8000> (OpenAPI docs at `/docs`) and the worker's probes and
metrics at <http://localhost:8001>. See [Run locally](docs/content/getting-started/local-stack.md) and
[Tests and checks](docs/content/getting-started/tests-and-checks.md).

## Layout

- `app/`: the API, the worker, their unit and integration tests, and all database code
  (migrations, role scripts, seed data).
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
