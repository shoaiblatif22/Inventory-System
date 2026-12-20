"""Logs, traces and metrics with OpenTelemetry.

Logs always go to stdout, each line tagged with the current trace and span IDs. When
OTEL_EXPORTER_OTLP_ENDPOINT is set (for example http://alloy:4318), traces of every request and
SQL statement, HTTP and connection-pool metrics, and the same logs are also sent there over OTLP
(HTTP/protobuf). With no endpoint nothing is exported and the OpenTelemetry API stays a no-op.
The standard OTEL_* environment variables (headers, sampling, resource attributes) still apply.
"""

import logging
import time
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.logging import LoggingInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from app.config import Settings

LOG_FORMAT = (
    "%(asctime)s %(levelname)s %(name)s "
    "trace_id=%(otelTraceID)s span_id=%(otelSpanID)s %(message)s"
)
# Kubernetes and Compose probe these every few seconds; tracing or logging them is noise.
UNTRACED_PATHS = ("/health", "/ready")

request_log = logging.getLogger("app.requests")


def setup_telemetry(api: FastAPI, settings: Settings) -> None:
    """Configure logging and, if an OTLP endpoint is set, export traces, metrics and logs."""
    exporting = settings.otel_exporter_otlp_endpoint is not None
    if settings.otel_exporter_otlp_endpoint is not None:
        _start_exporters(
            settings.otel_exporter_otlp_endpoint.rstrip("/"),
            Resource.create({"service.name": settings.otel_service_name}),
        )
        FastAPIInstrumentor.instrument_app(api, excluded_urls=",".join(UNTRACED_PATHS))
        SQLAlchemyInstrumentor().instrument()
    # Adds the trace and span IDs to every log record and, when exporting, a handler that
    # sends each record to the OTLP logger provider set above.
    LoggingInstrumentor().instrument(
        inject_trace_context=True, enable_log_auto_instrumentation=exporting,
    )
    logging.basicConfig(level=settings.log_level.upper(), format=LOG_FORMAT)
    api.middleware("http")(_log_request)


def _start_exporters(endpoint: str, resource: Resource) -> None:
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces")),
    )
    trace.set_tracer_provider(tracer_provider)

    metrics.set_meter_provider(MeterProvider(
        resource=resource,
        metric_readers=[PeriodicExportingMetricReader(
            OTLPMetricExporter(endpoint=f"{endpoint}/v1/metrics"),
        )],
    ))

    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter(endpoint=f"{endpoint}/v1/logs")))
    set_logger_provider(logger_provider)


async def _log_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """One log line per request, written inside the request's span so it carries its trace ID."""
    if request.url.path in UNTRACED_PATHS:
        return await call_next(request)
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        request_log.exception("%s %s failed", request.method, request.url.path)
        raise
    request_log.info(
        "%s %s %d %.1fms", request.method, request.url.path, response.status_code,
        (time.perf_counter() - started) * 1000,
    )
    return response
