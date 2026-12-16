# Local observability

The `observability` profile is an opt-in, local-development evidence stack. It is not a production
monitoring service and contains no emergency, clinical, patient, participant, or real-incident data.
Normal application startup keeps `OBSERVABILITY_ENABLED=false` and creates no OTLP exporter.

## Start and verify

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-local.ps1 `
  -WithObservability
docker compose --env-file .env.local --profile app --profile observability ps
.\.venv\Scripts\python.exe .\scripts\smoke_observability.py
```

Open Grafana at `http://localhost:3000`. It is anonymous Viewer-only: local operators can inspect
provisioned dashboards but cannot edit configuration. The fixed Envoy ingress binds that port only
to loopback. Collector OTLP, Prometheus, Loki, Tempo, and relay metrics remain on the internal
Compose network and have no host port.

The smoke fails unless all of the following are true:

- an injected W3C `traceparent` survives the API boundary and the response returns the same trace;
- Tempo contains the correlated server span with no events and only allow-listed attributes;
- Loki contains the correlated fixed-body `operational_metadata` record and only allow-listed
  metadata keys;
- Prometheus reports the API target up and no forbidden label names on `last_mile_*` series; and
- Grafana provisioned exactly the reviewed Prometheus/Loki/Tempo data sources and three dashboards.

On 2026-08-02 the live profile additionally reported 8/8 scrape targets up, four rule groups,
15/15 rules healthy, three provisioned data sources, and three provisioned dashboards. This is
repeatable local runtime evidence, not a performance, alert-delivery, production-availability, or
long-retention claim.

## Data flow and privacy contract

```text
FastAPI -- bounded OTLP traces + metadata logs --> Collector --> Tempo / Loki
FastAPI / outbox relay -- private /metrics ------> Prometheus --> Grafana
```

The application accepts only W3C `traceparent`; it never accepts or exports baggage. Span names are
rewritten to bounded operation codes. Exception events, request/response bodies, raw URLs,
identifiers, prompts, transcripts, object keys, subject claims, and correlation IDs are not
exported. General Python logs are not connected to OTLP: only a dedicated direct SDK emitter can
produce a fixed-body operational record. The Collector applies a second allow-list and Prometheus
drops identifier/path/address-like label names before ingestion.

Metrics use reviewed, low-cardinality codes. Hard-safety counters are explicitly present at zero so
an absent detector is not confused with a clean result. Counters increment only at their matching
policy boundary, such as mandatory-human-gate bypass detection, allow-list rejection, budget
overspend, agent proposal completion, human-gate decisions, or Valkey outbox publication.

## Storage and resource bounds

- Prometheus retention is 24 hours and at most 1 GiB.
- Loki and Tempo retain local data for 24 hours.
- Each observability container has a 384 MiB Compose memory limit.
- All five images use reviewed tag-plus-digest references.
- Named volumes survive normal `stop-local.ps1`; no normal command deletes evidence volumes.

The local profile has no external notification channel, TLS, multi-user Grafana authentication,
high availability, backup/restore proof, long-run cardinality test, or production retention policy.
Do not reinterpret it as release-grade monitoring.
