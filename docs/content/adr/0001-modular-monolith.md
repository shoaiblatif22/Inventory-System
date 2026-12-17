# ADR 0001: Start with a modular monolith

**Status:** Accepted

## Context

Catalogue, stock, till, stocktake, manual entry and integrations are distinct
features, but their boundaries are still evolving. Inventory operations need
consistent updates, and the team does not yet need independent deployments.
Microservices would add network failures, distributed data consistency,
observability and deployment overhead before there is a clear benefit.

## Decision

Keep the features in separate Python packages in one application. Code outside a
feature calls it through `app.modules.<feature>.service`.
Keep persistence, implementation and package initializers private. `app/__main__.py`
composes the HTTP application; `app/database/db.py` and `app/health.py` hold the shared
database sessions and probes.
CI runs import-linter on the checkout. The unit-test suite also verifies that
import-linter rejects deliberately broken imports in temporary copies.

Stock is the sole owner of stock levels. Other features request stock changes
through the stock service. Since [ADR 0004](0004-database-per-module.md) each
module also has its own database, so data ownership is enforced by where the
tables live, not only by imports.

## When to revisit

Consider extracting a module when production data shows that it needs independent
scaling or failure isolation, or when a separate owning team needs to release it
independently and coordinated deployments repeatedly block delivery. Before
extracting, confirm that its service API and data ownership are stable and that
cross-module workflows can tolerate network failures and any change in consistency
semantics.
