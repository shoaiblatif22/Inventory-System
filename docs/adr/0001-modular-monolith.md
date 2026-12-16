# ADR 0001: Start with a modular monolith

**Status:** Accepted

## Context

Catalogue, stock, till, stocktake, manual entry and integrations are distinct
features, but their boundaries are still evolving. Inventory operations need
consistent updates, and the team does not yet need independent deployments.
Microservices would add network failures, distributed data consistency,
observability and deployment overhead before there is a clear benefit.

## Decision

Keep the features in separate Python packages in one application. The API and
background worker can call a feature through `app.modules.<feature>.service`.
Keep persistence, implementation and package initializers private. `app/main.py`
composes the HTTP application; `app/platform` holds shared infrastructure.
CI runs import-linter on the checkout. The unit-test suite also verifies that
import-linter rejects deliberately broken imports in temporary copies.

Stock is the sole owner of writes to `stock_movements` and `quantity_on_hand`.
Other features request stock changes through the stock service. Today, that
service owns the in-memory balance (exposed as `quantity` in the HTTP API).
Compose initializes an inventory schema that is not yet used for persistence.
When persistence is introduced, keep the movement and balance update in one
stock-owned transaction, and restrict writes to stock's persistence code.
Import-linter enforces Python imports, not SQL permissions; database access
controls should be addressed with the schema.

## When to revisit

Consider extracting a module when production data shows that it needs independent
scaling or failure isolation, or when a separate owning team needs to release it
independently and coordinated deployments repeatedly block delivery. Before
extracting, confirm that its service API and data ownership are stable and that
cross-module workflows can tolerate network failures and any change in consistency
semantics.
