"""Privacy-bounded application telemetry.

Only reviewed operational codes enter OTLP. General application logs, request
bodies, URLs, identifiers, prompts, transcripts, and exception messages are
never attached to this exporter. The Collector applies a second allow-list.
"""

from __future__ import annotations

import re
import time
from collections.abc import Mapping
from contextlib import AbstractContextManager

from opentelemetry import trace
from opentelemetry._logs import Logger, SeverityNumber
from opentelemetry.context import Context, get_current
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.propagate import inject
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import Span, SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from backend.app.settings import Settings

_CODE_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,63}$")
_OPERATIONAL_LOGGER_NAME = "last_mile.operational_metadata"


def safe_code(value: str, *, fallback: str = "unknown") -> str:
    """Return a bounded low-cardinality code, never arbitrary user text."""

    normalized = value.strip().lower()
    return normalized if _CODE_PATTERN.fullmatch(normalized) else fallback


def safe_http_route(route_path: object) -> str:
    """Keep only Starlette route templates; raw unmatched URL paths are forbidden."""

    if not isinstance(route_path, str) or not route_path.startswith("/"):
        return "unmatched"
    if len(route_path) > 160 or not re.fullmatch(r"/[A-Za-z0-9_{}./:-]*", route_path):
        return "unmatched"
    return route_path


class TelemetryRuntime:
    """Own application-scoped tracing and a metadata-only OTLP log handler."""

    def __init__(self, settings: Settings) -> None:
        self.enabled = settings.observability_enabled
        self._tracer_provider: TracerProvider | None = None
        self._logger_provider: LoggerProvider | None = None
        self._otel_logger: Logger | None = None

        if not self.enabled:
            self.tracer = trace.get_tracer("last-mile-disabled")
            return

        endpoint = settings.otel_exporter_otlp_endpoint
        if endpoint is None:  # Settings validation makes this unreachable.
            raise RuntimeError("OTEL_EXPORTER_OTLP_ENDPOINT_REQUIRED")
        resource = Resource.create(
            {
                "service.name": "last-mile-api",
                "service.namespace": "last-mile-mumbai",
                "service.version": safe_code(settings.app_version, fallback="unknown-version"),
                "deployment.environment.name": safe_code(settings.app_env),
            }
        )
        provider = TracerProvider(
            resource=resource,
            sampler=ParentBased(TraceIdRatioBased(settings.otel_trace_sample_ratio)),
        )
        provider.add_span_processor(
            BatchSpanProcessor(
                OTLPSpanExporter(
                    endpoint=f"{endpoint}/v1/traces",
                    timeout=settings.otel_export_timeout_s,
                ),
                max_queue_size=512,
                max_export_batch_size=128,
                schedule_delay_millis=1_000,
                export_timeout_millis=int(settings.otel_export_timeout_s * 1_000),
            )
        )
        self._tracer_provider = provider
        self.tracer = provider.get_tracer("last-mile-api", settings.app_version)

        if settings.otel_log_export_enabled:
            logger_provider = LoggerProvider(resource=resource)
            logger_provider.add_log_record_processor(
                BatchLogRecordProcessor(
                    OTLPLogExporter(
                        endpoint=f"{endpoint}/v1/logs",
                        timeout=settings.otel_export_timeout_s,
                    ),
                    max_queue_size=512,
                    max_export_batch_size=128,
                    schedule_delay_millis=1_000,
                    export_timeout_millis=int(settings.otel_export_timeout_s * 1_000),
                )
            )
            self._logger_provider = logger_provider
            self._otel_logger = logger_provider.get_logger(
                _OPERATIONAL_LOGGER_NAME,
                settings.app_version,
            )

    def start_http_span(self, headers: Mapping[str, str]) -> AbstractContextManager[Span]:
        """Start a server span, accepting only W3C traceparent (never baggage)."""

        parent: Context | None = None
        traceparent = headers.get("traceparent")
        if traceparent:
            parent = TraceContextTextMapPropagator().extract(
                carrier={"traceparent": traceparent}
            )
        return self.tracer.start_as_current_span(
            "last-mile-operation",
            context=parent,
            kind=SpanKind.SERVER,
            attributes={
                "last_mile.operation": "http.request",
                "last_mile.component": "api",
                "last_mile.local_remote": "local",
            },
            record_exception=False,
            set_status_on_exception=False,
        )

    def finish_http_span(self, span: Span, *, method: str, status_code: int) -> None:
        method_code = safe_code(method, fallback="other")
        outcome = f"{status_code // 100}xx" if 100 <= status_code <= 599 else "invalid_status"
        span.set_attribute("http.request.method", method_code.upper())
        span.set_attribute("http.response.status_code", status_code)
        span.set_attribute("last_mile.outcome", outcome)
        if status_code >= 500:
            span.set_status(Status(StatusCode.ERROR, "http_5xx"))
            span.set_attribute("last_mile.error_code", "http_5xx")
        self.emit_operational_event(
            "http.request.completed",
            operation=f"http.{method_code}",
            component="api",
            outcome=outcome,
        )

    def response_traceparent(self) -> str | None:
        """Create the standard correlation header for the active valid span."""

        carrier: dict[str, str] = {}
        inject(carrier)
        return carrier.get("traceparent")

    def metric_exemplar(self) -> dict[str, str] | None:
        context = trace.get_current_span().get_span_context()
        if not context.is_valid or not context.trace_flags.sampled:
            return None
        return {"trace_id": format(context.trace_id, "032x")}

    def emit_operational_event(
        self,
        event_name: str,
        *,
        operation: str,
        component: str,
        outcome: str,
        error_code: str | None = None,
    ) -> None:
        """Export one body-free, low-cardinality operational event."""

        if self._otel_logger is None:
            return
        extra = {
            "last_mile.telemetry.classification": "operational_metadata",
            "last_mile.event_name": safe_code(event_name),
            "last_mile.operation": safe_code(operation),
            "last_mile.component": safe_code(component),
            "last_mile.outcome": safe_code(outcome),
        }
        if error_code is not None:
            extra["last_mile.error_code"] = safe_code(error_code)
        # The body is a fixed code and is overwritten by the Collector as a
        # second privacy boundary. Direct SDK emission also prevents general
        # Python logs from ever reaching the OTLP exporter.
        now_ns = time.time_ns()
        self._otel_logger.emit(
            timestamp=now_ns,
            observed_timestamp=now_ns,
            context=get_current(),
            severity_number=SeverityNumber.INFO,
            severity_text="INFO",
            body="operational_metadata",
            attributes=extra,
            event_name=safe_code(event_name),
        )

    def shutdown(self) -> None:
        self._otel_logger = None
        if self._logger_provider is not None:
            self._logger_provider.shutdown()
            self._logger_provider = None
        if self._tracer_provider is not None:
            self._tracer_provider.shutdown()
            self._tracer_provider = None
