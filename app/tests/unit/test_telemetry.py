import logging
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.logging import LoggingInstrumentor

from app.config import Settings
from app.telemetry import setup_telemetry


@pytest.fixture
def api() -> Iterator[FastAPI]:
    api = FastAPI()

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @api.get("/products")
    def products() -> list[str]:
        return []

    yield api
    LoggingInstrumentor().uninstrument()


def request_logs(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == "app.requests"]


def test_without_an_endpoint_requests_are_logged_but_nothing_is_traced(
    api: FastAPI, caplog: pytest.LogCaptureFixture,
) -> None:
    setup_telemetry(api, Settings(otel_exporter_otlp_endpoint=None))

    with caplog.at_level(logging.INFO), TestClient(api) as client:
        client.get("/products")

    [record] = request_logs(caplog)
    assert record.getMessage().startswith("GET /products 200 ")
    assert record.otelTraceID == "0"


def test_with_an_endpoint_request_logs_carry_the_request_trace_id(
    api: FastAPI, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TIMEOUT", "1")  # give up on exports quickly at exit
    # Nothing listens here; exports fail in the background without affecting requests.
    setup_telemetry(api, Settings(otel_exporter_otlp_endpoint="http://127.0.0.1:9"))

    with caplog.at_level(logging.INFO), TestClient(api) as client:
        client.get("/products")
        client.get("/health")  # probes are neither traced nor logged

    [record] = request_logs(caplog)
    assert record.getMessage().startswith("GET /products 200 ")
    assert len(record.otelTraceID) == 32 and record.otelTraceID != "0" * 32
