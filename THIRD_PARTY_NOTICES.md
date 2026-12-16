# Third-party notices and preliminary inventory

This file identifies major declared components to support review. It is **not yet a complete
transitive SBOM or legal opinion**. Exact resolved versions are in `uv.lock` and
`frontend/pnpm-lock.yaml`; Compose tags are development references and must be replaced by reviewed
digests for a frozen release. Verify every upstream licence/NOTICE against the exact artifact.

## Python/application dependencies

| Component | Declared purpose | Expected upstream licence; verify exact release |
|---|---|---|
| FastAPI | HTTP/WebSocket framework | MIT |
| Uvicorn | ASGI server | BSD-3-Clause |
| Pydantic / pydantic-settings | schemas/configuration | MIT |
| SQLAlchemy / Alembic | persistence/migrations | MIT |
| aiosqlite / asyncpg | database drivers | MIT / Apache-2.0 |
| boto3 / botocore | authenticated S3-compatible ordinary-object adapter | Apache-2.0 |
| valkey-py | Valkey Streams client | MIT |
| LangGraph | workflow abstractions | MIT |
| NetworkX | graph algorithms | BSD-3-Clause |
| OpenAI Python SDK | optional remote API client | Apache-2.0; external service terms separately apply |
| OR-Tools | optimization | Apache-2.0 |
| Shapely | geometry | BSD-3-Clause |
| httpx | HTTP client | BSD-3-Clause |
| jsonschema | schema validation | MIT |
| prometheus-client | metrics | Apache-2.0 |
| PyJWT / cryptography | token/cryptography support | MIT / dual Apache-2.0 or BSD |
| orjson | JSON | Apache-2.0 OR MIT |
| structlog | structured logging | Apache-2.0 OR MIT |
| pytest / pytest-asyncio / Hypothesis | tests | MIT / MIT / MPL-2.0 |
| Ruff / mypy | lint/type checking | MIT / MIT |
| faster-whisper / CTranslate2 / FFmpeg | optional local speech path | MIT / MIT / LGPL-or-GPL build-dependent; inspect exact binary/build flags |
| jiwer / soundfile | speech metrics/audio | Apache-2.0 / BSD-3-Clause; libsndfile is LGPL-2.1-or-later |
| pandas / Polars / SciPy / scikit-learn / statsmodels / Matplotlib | research analysis | BSD/MIT/PSF-family; verify each exact distribution |

## Frontend/tooling

| Component | Purpose | Expected upstream licence; verify exact release |
|---|---|---|
| React / React DOM | role UI | MIT |
| TypeScript | type checker/compiler | Apache-2.0 |
| Vite / `@vitejs/plugin-react` | build/dev tooling | MIT |
| Vitest | frontend tests | MIT |
| Node.js | JavaScript runtime | MIT plus bundled third-party notices |
| pnpm / Corepack | package management | MIT |

## Declared infrastructure and future research stack

| Component | Purpose | Expected upstream licence / obligation |
|---|---|---|
| PostgreSQL / PostGIS | authoritative/spatial database | PostgreSQL Licence / GPL-2.0-or-later |
| Valkey | events/cache instances | BSD-3-Clause |
| SeaweedFS community | ordinary/sensitive object stores | Apache-2.0 |
| Keycloak | local OIDC scaffold | Apache-2.0 |
| Envoy | optional exact-destination egress proxy | Apache-2.0 |
| OSRM backend | static routing | BSD-2-Clause |
| Eclipse SUMO | traffic simulation | EPL-2.0 |
| Ollama runtime | local model service | MIT; model weights reviewed separately |
| qwen3.5:4b candidate | potential local model weights | Candidate only; verify exact artifact/tag/licence/digest before use or redistribution |
| OpenTelemetry Python SDK/exporter, Collector / Prometheus | opt-in local traces, metadata logs, and aggregate metrics | Apache-2.0 |
| Grafana OSS / Loki / Tempo | opt-in local dashboards, metadata logs, and traces | AGPL-3.0-only; distribution/modification obligations require review |
| Restic | future encrypted backup adapter | BSD-2-Clause |
| Docker Engine/Moby / Compose | reference container runtime | Apache-2.0 |
| Docker Desktop | optional Windows convenience | Proprietary terms; not required and not part of the open-source claim |

## Maps, data, and media

- OpenStreetMap-derived data is ODbL 1.0 and requires visible “© OpenStreetMap contributors”
  attribution plus source/extract date and derivative-database compliance where applicable.
- Geofabrik extracts, if used, retain OSM/ODbL terms and supplier attribution.
- Planetiler is Apache-2.0; PMTiles/MapLibre implementations are generally BSD-3-Clause, but exact
  packages/releases must be inventoried when added.
- Styles, glyphs, sprites, fonts, icons, impulse responses, and noise/audio files are separate
  artifacts. None is approved merely because the rendering or augmentation tool is open source.
- Participant recordings are governed by ethics/consent/access restrictions, not an open-source
  software licence, and are not distributed by default.

## External service

The OpenAI API is not bundled software. It is optional, proprietary, metered, and governed by the
user/account's applicable service terms and data controls. Its use must never be included in a claim
that the whole system is open source, fully offline, or guaranteed free of cost.

Apache License and other SPDX names in this file are identifiers, not substitutes for upstream
licence texts/NOTICE files. The final bundle must carry all notices required by the exact artifacts.
