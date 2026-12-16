# Inventory System

Inventory management API for small and medium businesses: a FastAPI service and a background
worker on PostgreSQL 18 and RabbitMQ.

**Documentation:** <https://shoaiblatif22.github.io/Inventory-System/>. The source is in
[`docs/`](docs/), built with Docusaurus from [`website/`](website/).

## Quick start

```sh
docker compose up --wait --wait-timeout 120
curl --fail http://localhost:8000/health
```

The API is at <http://localhost:8000> (OpenAPI docs at `/docs`) and the worker's probes and
metrics at <http://localhost:8001>. See [Run locally](docs/getting-started/local-stack.md) and
[Tests and checks](docs/getting-started/tests-and-checks.md).

## Edit the documentation

Add or change Markdown in `docs/`; the sidebar follows the folders. To preview:

```sh
cd website
npm ci
npm start
```

CI builds the site on every pull request (broken links fail the build) and publishes it to
GitHub Pages from `main`.
