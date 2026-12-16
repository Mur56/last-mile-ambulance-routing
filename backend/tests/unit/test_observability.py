from __future__ import annotations

from typing import Any

import pytest
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import ValidationError

import backend.app.observability as observability
from backend.app.observability import TelemetryRuntime, safe_code, safe_http_route
from backend.app.settings import Settings


def test_telemetry_export_requires_allowlisted_origin() -> None:
    with pytest.raises(ValidationError, match="OTEL_EXPORTER_OTLP_ENDPOINT"):
        Settings(_env_file=None, observability_enabled=True)

    with pytest.raises(ValidationError, match="outside OTEL_ALLOWED_HOSTS"):
        Settings(
            _env_file=None,
            observability_enabled=True,
            otel_exporter_otlp_endpoint="http://untrusted.example:4318",
        )

    for unsafe in (
        "ftp://otel-collector:4318",
        "http://user:secret@otel-collector:4318",
        "http://otel-collector:4318/v1/traces",
        "http://otel-collector:4318?token=secret",
    ):
        with pytest.raises(ValidationError):
            Settings(
                _env_file=None,
                observability_enabled=True,
                otel_exporter_otlp_endpoint=unsafe,
            )


def test_safe_summary_never_discloses_telemetry_destination() -> None:
    settings = Settings(
        _env_file=None,
        observability_enabled=True,
        otel_exporter_otlp_endpoint="http://otel-collector:4318",
    )

    summary = settings.safe_summary()
    assert summary["observability_enabled"] is True
    assert summary["otel_log_export_enabled"] is True
    assert "otel_exporter_otlp_endpoint" not in summary
    assert "4318" not in str(summary)


def test_low_cardinality_codes_and_routes_fail_closed() -> None:
    assert safe_code("HTTP.REQUEST") == "http.request"
    assert safe_code("patient name / transcript") == "unknown"
    assert safe_code("x" * 65) == "unknown"
    assert safe_http_route("/api/v1/incidents/{incident_id}") == (
        "/api/v1/incidents/{incident_id}"
    )
    assert safe_http_route(None) == "unmatched"
    assert safe_http_route("https://example.invalid/private") == "unmatched"


def test_trace_context_and_metadata_log_are_correlated_without_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    span_exporter = InMemorySpanExporter()
    log_exporter = InMemoryLogRecordExporter()
    monkeypatch.setattr(
        observability,
        "OTLPSpanExporter",
        lambda **_kwargs: span_exporter,
    )
    monkeypatch.setattr(
        observability,
        "OTLPLogExporter",
        lambda **_kwargs: log_exporter,
    )
    settings = Settings(
        _env_file=None,
        app_version="test-1",
        observability_enabled=True,
        otel_exporter_otlp_endpoint="http://otel-collector:4318",
    )
    runtime = TelemetryRuntime(settings)
    upstream_trace_id = "1234567890abcdef1234567890abcdef"

    with runtime.start_http_span(
        {"traceparent": f"00-{upstream_trace_id}-1234567890abcdef-01"}
    ) as span:
        runtime.finish_http_span(span, method="GET", status_code=200)
        traceparent = runtime.response_traceparent()
    runtime.shutdown()

    assert traceparent is not None
    assert traceparent.split("-")[1] == upstream_trace_id
    spans = span_exporter.get_finished_spans()
    assert len(spans) == 1
    assert format(spans[0].context.trace_id, "032x") == upstream_trace_id
    assert spans[0].events == ()
    assert spans[0].attributes == {
        "last_mile.operation": "http.request",
        "last_mile.component": "api",
        "last_mile.local_remote": "local",
        "http.request.method": "GET",
        "http.response.status_code": 200,
        "last_mile.outcome": "2xx",
    }

    records = log_exporter.get_finished_logs()
    assert len(records) == 1
    record: Any = records[0]
    attributes = record.log_record.attributes
    assert record.log_record.body == "operational_metadata"
    assert attributes["last_mile.telemetry.classification"] == "operational_metadata"
    assert attributes["last_mile.event_name"] == "http.request.completed"
    assert "patient" not in str(record).lower()
    assert "transcript" not in str(record).lower()
