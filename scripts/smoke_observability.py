"""Fail-closed smoke for the local, privacy-filtered observability profile."""

from __future__ import annotations

import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from typing import Any

API_ORIGIN = "http://127.0.0.1:8000"
GRAFANA_ORIGIN = "http://127.0.0.1:3000"


def _json_request(
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    timeout: float = 10,
) -> tuple[int, Mapping[str, str], Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError("Observability smoke permits loopback HTTP origins only")
    request = urllib.request.Request(  # noqa: S310 - exact loopback origin checked above
        url, headers=dict(headers or {})
    )
    try:
        with urllib.request.urlopen(  # noqa: S310 - exact loopback origin checked above
            request, timeout=timeout
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
            return response.status, dict(response.headers.items()), payload
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        payload = json.loads(raw.decode("utf-8")) if raw else {}
        return exc.code, dict(exc.headers.items()), payload


def _grafana_proxy(uid: str, path: str, query: Mapping[str, str] | None = None) -> str:
    encoded = urllib.parse.urlencode(query or {})
    suffix = f"?{encoded}" if encoded else ""
    return f"{GRAFANA_ORIGIN}/api/datasources/proxy/uid/{uid}{path}{suffix}"


def _poll(check: Any, *, timeout_s: float = 45) -> Any:
    deadline = time.monotonic() + timeout_s
    last: Any = None
    while time.monotonic() < deadline:
        last = check()
        if last:
            return last
        time.sleep(1)
    raise RuntimeError(f"OBSERVABILITY_EVIDENCE_TIMEOUT:{last!r}")


def main() -> int:
    trace_id = secrets.token_hex(16)
    parent_span_id = secrets.token_hex(8)
    status, response_headers, body = _json_request(
        f"{API_ORIGIN}/health/live",
        headers={"traceparent": f"00-{trace_id}-{parent_span_id}-01"},
    )
    response_traceparent = response_headers.get("traceparent", "")
    if status != 200 or body != {"status": "alive"}:
        raise RuntimeError("API_LIVENESS_FAILED")
    if response_traceparent.split("-")[1:2] != [trace_id]:
        raise RuntimeError("TRACE_CONTEXT_NOT_PROPAGATED")

    grafana_status, _, grafana_health = _json_request(f"{GRAFANA_ORIGIN}/api/health")
    if grafana_status != 200 or grafana_health.get("database") != "ok":
        raise RuntimeError("GRAFANA_NOT_HEALTHY")
    _, _, dashboards = _json_request(f"{GRAFANA_ORIGIN}/api/search?type=dash-db")
    dashboard_uids = {item.get("uid") for item in dashboards}
    expected_dashboards = {
        "last-mile-system",
        "last-mile-safety",
        "last-mile-providers-agents",
    }
    if dashboard_uids != expected_dashboards:
        raise RuntimeError("GRAFANA_DASHBOARD_PROVISIONING_MISMATCH")
    _, _, datasources = _json_request(f"{GRAFANA_ORIGIN}/api/datasources")
    datasource_uids = {item.get("uid") for item in datasources}
    if datasource_uids != {"prometheus", "loki", "tempo"}:
        raise RuntimeError("GRAFANA_DATASOURCE_PROVISIONING_MISMATCH")

    def tempo_evidence() -> int | None:
        tempo_status, _, payload = _json_request(
            _grafana_proxy("tempo", f"/api/traces/{trace_id}")
        )
        if tempo_status != 200:
            return None
        batches = payload.get("batches", []) if isinstance(payload, dict) else []
        resource_allowlist = {
            "service.name",
            "service.namespace",
            "service.version",
            "deployment.environment.name",
        }
        span_allowlist = {
            "last_mile.operation",
            "last_mile.component",
            "last_mile.local_remote",
            "last_mile.outcome",
            "last_mile.error_code",
            "http.request.method",
            "http.response.status_code",
        }
        span_count = 0
        for batch in batches:
            resource_keys = {
                item.get("key") for item in batch.get("resource", {}).get("attributes", [])
            }
            if not resource_keys <= resource_allowlist:
                raise RuntimeError("TEMPO_RESOURCE_PRIVACY_ALLOWLIST_FAILED")
            for scope in batch.get("scopeSpans", []):
                for span in scope.get("spans", []):
                    span_count += 1
                    if span.get("name") != "http.request" or span.get("events"):
                        raise RuntimeError("TEMPO_SPAN_PRIVACY_ALLOWLIST_FAILED")
                    span_keys = {item.get("key") for item in span.get("attributes", [])}
                    if not span_keys <= span_allowlist:
                        raise RuntimeError("TEMPO_ATTRIBUTE_PRIVACY_ALLOWLIST_FAILED")
        return span_count or None

    tempo_batches = _poll(tempo_evidence)

    def prometheus_evidence() -> int | None:
        prom_status, _, payload = _json_request(
            _grafana_proxy(
                "prometheus",
                "/api/v1/query",
                {"query": 'up{job="last-mile-api"}'},
            )
        )
        if prom_status != 200 or payload.get("status") != "success":
            return None
        rows = payload.get("data", {}).get("result", [])
        if not rows or rows[0].get("value", [None, "0"])[1] != "1":
            return None
        return len(rows)

    prometheus_targets = _poll(prometheus_evidence)
    prom_status, _, series_payload = _json_request(
        _grafana_proxy(
            "prometheus",
            "/api/v1/series",
            {"match[]": '{__name__=~"last_mile_.*"}'},
        )
    )
    if prom_status != 200 or series_payload.get("status") != "success":
        raise RuntimeError("PROMETHEUS_SERIES_AUDIT_FAILED")
    forbidden_label = re.compile(
        r"(?i)(route|path|url|query|subject|user|address|participant|patient|"
        r"transcript|object_key|reservation|incident|correlation|authorization|cookie|"
        r"uuid|(^|_)id($|_))"
    )
    if any(
        forbidden_label.search(label_name)
        for series in series_payload.get("data", [])
        for label_name in series
    ):
        raise RuntimeError("PROMETHEUS_PRIVACY_LABEL_AUDIT_FAILED")

    def loki_evidence() -> int | None:
        now_ns = time.time_ns()
        loki_status, _, payload = _json_request(
            _grafana_proxy(
                "loki",
                "/loki/api/v1/query_range",
                {
                    "query": '{service_name="last-mile-api"}',
                    "start": str(now_ns - 120_000_000_000),
                    "end": str(now_ns),
                    "limit": "200",
                    "direction": "backward",
                },
            )
        )
        if loki_status != 200 or payload.get("status") != "success":
            return None
        allowed_stream_keys = {
            "deployment_environment_name",
            "detected_level",
            "flags",
            "last_mile_component",
            "last_mile_error_code",
            "last_mile_event_name",
            "last_mile_operation",
            "last_mile_outcome",
            "last_mile_telemetry_classification",
            "observed_timestamp",
            "scope_name",
            "scope_version",
            "service_name",
            "service_namespace",
            "service_version",
            "severity_number",
            "severity_text",
            "span_id",
            "trace_id",
        }
        for stream in payload.get("data", {}).get("result", []):
            stream_metadata = stream.get("stream", {})
            if not set(stream_metadata) <= allowed_stream_keys:
                raise RuntimeError("LOKI_METADATA_PRIVACY_ALLOWLIST_FAILED")
            for value in stream.get("values", []):
                if len(value) < 2 or value[1] != "operational_metadata":
                    continue
                metadata = value[2] if len(value) > 2 and isinstance(value[2], dict) else {}
                if (
                    stream_metadata.get("trace_id") == trace_id
                    or metadata.get("trace_id") == trace_id
                ):
                    return 1
        return None

    loki_records = _poll(loki_evidence)
    print(
        json.dumps(
            {
                "ok": True,
                "trace_context_correlated": True,
                "tempo_spans": tempo_batches,
                "loki_correlated_records": loki_records,
                "prometheus_api_targets_up": prometheus_targets,
                "grafana_dashboards": len(dashboard_uids),
                "grafana_datasources": len(datasource_uids),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
