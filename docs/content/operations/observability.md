---
title: Observability
sidebar_position: 2
---

The API writes logs to stdout and, when a collector is set, sends traces, metrics and logs with
[OpenTelemetry](https://opentelemetry.io/) over OTLP. In Kubernetes that collector is Grafana
Alloy, which ships traces to Tempo, logs to Loki and metrics to Prometheus, all shown in
Grafana. The stack and the Helm chart that points the API at it live in Toolkit's
`deployments/` folder.

## What is recorded

| Signal | What | Where it comes from |
| --- | --- | --- |
| Traces | One span per HTTP request (route, status), with a child span per SQL statement and connection. | `opentelemetry-instrumentation-fastapi`, `-sqlalchemy` |
| Metrics | Request count, duration and response size by route, method and status; active requests; DB connection pool use. | The same instrumentations |
| Logs | One line per request (`GET /products 200 9.6ms`), uvicorn's own logs, errors with tracebacks, and anything logged with `logging`. Every line carries the trace and span ID. | `app/telemetry.py` |

`/health` and `/ready` are neither traced nor logged: probes call them every few seconds.

A stdout line looks like this; the same record in Loki has `trace_id` and `span_id` as
structured metadata, so Grafana links a log line to its trace and a trace to its logs:

```
2026-12-20 17:40:35,301 INFO app.requests trace_id=463e49e35992c076d1492b97b0dfd0ee span_id=b45003cbf7241f71 GET /back-office/products 200 47.2ms
```

## Settings

| Variable | Default | What it does |
| --- | --- | --- |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset | OTLP/HTTP collector, e.g. `http://alloy.observability.svc.cluster.local:4318`. Unset: nothing is exported and OpenTelemetry stays a no-op; logs still go to stdout. |
| `OTEL_SERVICE_NAME` | `inventory-system` | `service.name` on every trace, metric and log. |
| `LOG_LEVEL` | `INFO` | Root log level. |

The SDK's standard variables also work, for example `OTEL_RESOURCE_ATTRIBUTES` (the Helm chart
sets the pod, namespace and environment), `OTEL_EXPORTER_OTLP_HEADERS`,
`OTEL_TRACES_SAMPLER` and `OTEL_METRIC_EXPORT_INTERVAL`.

If the collector is down, requests are unaffected: exports retry in the background and are
dropped after their timeout.

## Add your own telemetry

Log with the standard library; the trace ID is added for you:

```python
import logging

log = logging.getLogger(__name__)
log.info("Imported %d products", count)
```

For an extra span around a slow step, use the OpenTelemetry API, which is a no-op without a
collector:

```python
from opentelemetry import trace

with trace.get_tracer(__name__).start_as_current_span("parse csv"):
    ...
```

## Try it locally

Compose has no collector, so locally the API only logs to stdout
(`docker compose logs -f api`). To see traces, run Toolkit's `deployments/` stack on kind, or
point `OTEL_EXPORTER_OTLP_ENDPOINT` at any OTLP collector you run yourself.
