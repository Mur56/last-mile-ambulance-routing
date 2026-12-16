# Local development

This is the runnable developer path. It uses fictional/synthetic data and is not an emergency,
clinical, hospital, or traffic-control deployment.

## First start (OpenAI selected)

1. Complete [Windows setup](windows-setup.md).
2. Create the ignored local environment file:

   ```powershell
   Copy-Item .env.example .env.local
   ```

3. Generate infrastructure secrets and enter the OpenAI API key through a hidden prompt:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-dev-secrets.ps1
   ```

   No secret value is printed. The key is stored only in ignored `.secrets/openai_api_key` and is
   mounted read-only at `/run/secrets/openai_api_key` inside the API container.

4. Start the core and application profiles:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-local.ps1
   ```

5. Inspect status without displaying environment or secret content:

   ```powershell
   docker compose --env-file .env.local ps
   docker compose --env-file .env.local logs --tail=100 api frontend
   ```

6. Optionally run one billable, fully synthetic OpenAI smoke through the application policy and
   budget controls:

   ```powershell
   .\.venv\Scripts\python.exe .\scripts\smoke_live_openai.py
   ```

   The script never reads the API key. It requires `provider_status=SUCCESS`, rejects fallback, and
   leaves the normal invocation, attempt, usage, and cost evidence in PostgreSQL.

7. Optionally validate the real loopback Keycloak Authorization Code + S256 PKCE boundary, bearer
   API access, single-use WebSocket ticket, exact subprotocol echo, and replay rejection:

   ```powershell
   .\.venv\Scripts\python.exe .\scripts\smoke_oidc_pkce.py `
     --acknowledge-local-development-identity
   ```

   Without the acknowledgement flag the command exits before reading any secret. The acknowledged
   path is fixed to `demo-dispatcher`, `.secrets/keycloak_dispatcher_password`, loopback Keycloak and
   Valkey, and a temporary loopback OIDC-mode API. It emits only stable stage markers: passwords,
   cookies, authorization codes, tokens, tickets, query values, and response bodies are never
   printed. Keycloak's Secure authentication cookies are bridged only for the immediately following
   request to the exact HTTP localhost login action because browsers treat localhost as potentially
   trustworthy while `httpx` applies the generic non-secure HTTP cookie rule. No realm or client
   policy is weakened.

Endpoints:

- frontend: `http://localhost:5173`
- API: `http://localhost:8000`
- Keycloak: `http://localhost:8081`
- ordinary S3-compatible endpoint: `http://localhost:8333`
- Grafana, only with `-WithObservability`: `http://localhost:3000`

PostgreSQL and both Valkey ports bind only to `127.0.0.1`. Sensitive SeaweedFS has no host port.

## Authentication modes and development identities

The default frontend uses explicit development headers so the fictional workflow is immediately
usable. To exercise the real local Keycloak boundary, rebuild the frontend and API with demo auth
disabled for that launch:

```powershell
$env:DEMO_AUTH_ENABLED = "false"
$env:VITE_AUTH_MODE = "oidc"
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-local.ps1 `
  -WithObservability
Remove-Item Env:DEMO_AUTH_ENABLED, Env:VITE_AUTH_MODE
```

In `APP_ENV=development` only, the guarded one-shot `keycloak-users-init` service idempotently
creates these fictional accounts. Passwords are random and remain only in their ignored secret
files; do not print them in a terminal, paste them into chat, or include them in screenshots.

| Username | Role/scope | Password file |
|---|---|---|
| `demo-dispatcher` | dispatcher | `.secrets/keycloak_dispatcher_password` |
| `demo-hospital` | hospital / `SIM-HOSP-SOUTH` | `.secrets/keycloak_hospital_password` |
| `demo-crew` | crew / `SIM-AMB-101` | `.secrets/keycloak_crew_password` |
| `demo-researcher` | researcher | `.secrets/keycloak_researcher_password` |
| `demo-auditor` | auditor | `.secrets/keycloak_auditor_password` |

The reserved `@last-mile.invalid` email addresses are fictional and cannot receive mail. The
initializer refuses to create these accounts outside the development environment. A protocol-level
smoke exercises Authorization Code + S256 PKCE, bearer API access, one-use WebSocket ticket mint,
handshake, and replay rejection without printing credentials or tokens:

```powershell
.\.venv\Scripts\python.exe .\scripts\smoke_oidc_pkce.py `
  --acknowledge-local-development-identity
```

## Optional observability profile

Start the app with the digest-pinned local telemetry stack:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-local.ps1 `
  -WithObservability
```

This switch sets `OBSERVABILITY_ENABLED=true` only for that launch and enables the
`observability` Compose profile. Without it, the API creates no OTLP exporter and makes no
Collector connection. Grafana is anonymous Viewer-only for local development and is reachable
only through the fixed ingress bound to `127.0.0.1`; Prometheus, Loki, Tempo, and the Collector
have no host ports. See [observability.md](observability.md) for retention, privacy, and validation.

## Provider modes

OpenAI remains the default user-selected mode. The API has an internal-only application network and
uses the fixed `openai-egress` CONNECT proxy, which permits only the explicitly supported official
destinations `api.openai.com:443` and `us.api.openai.com:443`. Set `OPENAI_BASE_URL` to the regional
hostname required by the OpenAI project. The API key is never passed through Compose environment
interpolation.

Enable both providers while keeping OpenAI selected:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-ollama-model.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-local.ps1 -WithOllama
```

Run Ollama only:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-local.ps1 -OllamaOnly
```

Provider failure must return a typed failure or use the rule/manual path. It must never invoke the
other provider automatically. `setup-ollama-model.ps1` downloads the reviewed `qwen3.5:4b`
artifact into the Docker volume, checks its digest prefix and Apache-2.0 licence, and writes an
ignored installed-model manifest. It is a multi-gigabyte optional download; the current verified
OpenAI configuration does not require it. A later no-download check is:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup-ollama-model.ps1 -VerifyOnly
```

The optional local speech model is similarly explicit and hash-checked:

```powershell
.\.venv\Scripts\python.exe .\scripts\setup_local_asr.py
.\.venv\Scripts\python.exe .\scripts\setup_local_asr.py --verify-only
```

Neither artifact is silently fetched during normal application startup. On this machine both
optional model downloads remain unperformed; the operational synthetic-audio fixture uses its
authored reference transcript and is correctly labelled `NOT_RUN_MANIFEST_REFERENCE`, not ASR.

## Stop safely

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\stop-local.ps1
```

This preserves named volumes and all secret files. There is deliberately no normal reset target.

## Useful Make targets

If GNU Make is installed, `make doctor`, `make secrets`, `make up-openai`,
`make up-dual`, `make up-ollama`, `make logs`, and `make down` wrap the same scripts. Direct
PowerShell commands are the authoritative Windows path. On a non-Windows host, override
`POWERSHELL=pwsh`.
