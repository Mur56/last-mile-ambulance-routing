# Last Mile Mumbai frontend

Vite + React + TypeScript role console for the simulation-only academic prototype.

## Runtime

- Node.js 24.x
- Corepack with the pinned pnpm version from `package.json`
- API base defaults to `/api/v1`
- Authentication defaults to the explicit development-only teaching mode

Windows PowerShell:

```powershell
cd frontend
corepack.cmd pnpm install --frozen-lockfile
corepack.cmd pnpm dev
```

POSIX shells:

```sh
cd frontend
corepack pnpm install --frozen-lockfile
corepack pnpm dev
```

Dependencies are pinned by `packageManager` and `pnpm-lock.yaml`.

## Verification commands

```powershell
cd frontend
corepack.cmd pnpm run typecheck
corepack.cmd pnpm test
corepack.cmd pnpm run build
```

On POSIX, use the same commands with `corepack pnpm` instead of `corepack.cmd pnpm`.

## Data and API behavior

- `VITE_API_BASE_URL` may override `/api/v1`.
- `VITE_AUTH_MODE=demo` is the teaching default. It emits `X-Demo-*` headers only in a Vite development build; those headers are labels, not authentication.
- `VITE_AUTH_MODE=oidc` enables Keycloak Authorization Code flow with S256 PKCE. It requires `VITE_OIDC_ISSUER` (for example `http://localhost:8081/realms/last-mile`) and `VITE_OIDC_CLIENT_ID=last-mile-web`. `VITE_OIDC_API_AUDIENCE` and `VITE_OIDC_API_CLIENT_ID` default to `last-mile-api`.
- The official Apache-2.0 `keycloak-js` adapter performs the callback, silent SSO check, proactive refresh, and logout. Access and refresh tokens remain in adapter memory; the application does not use local storage or expose a token in a URL.
- UI workspaces are projected from supported token roles. Hospital and crew workspaces also require their token's `hospital_code` or `ambulance_code`. A URL `?role=` value is accepted only when that workspace is already granted. Auditor access is presented as read-only. These UI controls supplement, but never replace, API authorization.
- In Vite development, an unavailable API activates the complete in-memory fixture dataset. It never mixes live and fixture resources in one screen.
- `VITE_ENABLE_FIXTURES=true` permits the same fallback in an explicit non-development preview. Production otherwise fails closed.
- The typed adapter maps the backend's canonical snake_case envelopes into UI models. Incident summaries are enriched with their snapshot and event read models before a live dashboard is shown.
- Mutations use the intake analyze route and include expected versions, `If-Match`, and an idempotency key. Analyze is synchronous and its result remains subject to human confirmation.
- OpenAI requires a fresh, explicit REMOTE-processing acknowledgement for each fully synthetic invocation. The acknowledgement resets after submission, incident changes, provider changes, or role changes. Ollama always sends `remote_processing_acknowledged: false`.
- Remote eligibility is narrower than “synthetic”: only the exact reviewed `sim-int-001` through `sim-int-010` benchmark scenario/text pairs may use OpenAI. Arbitrary typed text is remote-policy blocked and must use Ollama or the deterministic baseline.

## Event channel

The client implements the current incident-scoped server protocol in teaching mode: it subscribes with `incident_id` and `after_sequence`, validates every envelope and event, bounds its deduplication set, rejects cross-incident data, detects sequence gaps, reconnects with bounded exponential jitter, and refreshes the REST read model instead of trusting event payloads as state.

OIDC WebSocket transport currently fails closed with `AUTH_TRANSPORT_UNAVAILABLE`. Native browser WebSocket cannot set the `Authorization` handshake header required by the server. The client does not put bearer tokens in a URL, cookie, or WebSocket subprotocol. While blocked, the UI refreshes its authoritative REST read model every 15 seconds. The minimal single-use ticket contract required to close this boundary is documented in [docs/websocket-ticket-contract.md](docs/websocket-ticket-contract.md).

`VITE_WS_URL` may override the derived `/ws/v1/events` URL. It must be an absolute `ws:` or `wss:` URL without credentials; query strings and fragments are removed.

The user's deployment preference makes **REMOTE — OpenAI** the default selection for a *new* invocation. **LOCAL — Ollama** remains available. Existing revisions retain their recorded provider, and the client contains no cross-provider retry or fallback branch. A backend deterministic baseline is surfaced separately and is never described as a provider switch. The browser never receives an OpenAI API key or calls OpenAI directly.

All displayed incidents, hospitals, vehicles, locations, capacity, routes, and results are fictional fixtures. The UI permanently labels the system as a simulation and makes no clinical or real-world integration claim.
