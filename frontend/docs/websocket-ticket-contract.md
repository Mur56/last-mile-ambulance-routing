# Browser WebSocket handshake ticket contract

Status: implemented by the API and OIDC browser client. The default Compose build remains
`VITE_AUTH_MODE=demo`; set `VITE_AUTH_MODE=oidc` and rebuild the frontend image to exercise this
path with Keycloak.

## Why a ticket is required

The protected WebSocket currently accepts a bearer token only through the HTTP `Authorization` handshake header. Native browser `WebSocket` cannot set that header. A bearer token must not be copied into a URL, because URLs are commonly retained by browser history, reverse proxies, and access logs. Cookies would introduce a separate CSRF/session boundary.

The smallest compatible design is a short-lived, incident-scoped, single-use ticket minted over the already authenticated REST channel and presented as a WebSocket subprotocol.

## Mint request

`POST /api/v1/event-stream-tickets`

Headers:

```http
Authorization: Bearer <current access token>
Content-Type: application/json
Cache-Control: no-store
```

Body:

```json
{
  "incident_id": "<uuid>",
  "after_sequence": 42
}
```

Before minting, the server must validate the token exactly as a normal protected request, recheck the principal's current access to that incident, validate the non-negative sequence, enforce the request origin/CORS policy, and rate-limit tickets per subject and incident. Researcher-wide operational access remains forbidden.

Success is `201 Created`, with `Cache-Control: no-store`:

```json
{
  "websocket_subprotocol": "last-mile.events.v1.ticket.<base64url-opaque-ticket>",
  "incident_id": "<uuid>",
  "after_sequence": 42,
  "expires_at": "2026-08-02T00:00:30Z"
}
```

The response must not choose a WebSocket host. The browser uses its locally configured, allow-listed `VITE_WS_URL` and passes the returned value as the sole subprotocol:

```ts
new WebSocket(configuredWebSocketUrl, [response.websocket_subprotocol]);
```

## Ticket properties and redemption

- At least 128 bits from a cryptographically secure random source, encoded with unpadded base64url.
- Maximum lifetime 30 seconds and exactly one successful redemption.
- Stored server-side only as a cryptographic hash, with subject, normalized roles/resource-scope fingerprint, incident ID, starting sequence, allowed origin, access-token expiry, issued/expiry timestamps, and an atomic unused/used state.
- Redeemed atomically before `accept`; replay, expiry, origin mismatch, scope mismatch, or incident mismatch closes with 4401/4403 without revealing which ticket property failed.
- The server echoes the exact accepted protocol in `Sec-WebSocket-Protocol`. Proxies and application logs redact that header and all ticket values; metrics use only outcome codes.
- The established connection receives the redeemed principal, not a caller-supplied role. It continues current database scope checks. Its maximum lifetime cannot exceed the access-token expiry and should be short enough to require periodic re-minting with a refreshed bearer token.
- A reconnect always mints a new ticket after refreshing the bearer token. A ticket is never retried, persisted, placed in a query string, or sent to a different origin.

The existing event-envelope validation, sequence-gap handling, deduplication, backoff, and authoritative REST refresh remain unchanged after the transport becomes available.

## Implementation and deployment notes

- The API uses `VALKEY_EPHEMERAL_URL` (the isolated `valkey-ephemeral` Compose service). It stores
  only a SHA-256 ticket digest and an expiry-bounded grant; atomic `GETDEL` provides replay
  prevention. There is no in-memory or database fallback in OIDC mode.
- `WEBSOCKET_TICKET_TTL_S` is capped by configuration validation at 30 seconds. The default ticket
  rate limit is 10 issuances per subject and incident per 60 seconds. An established connection is
  closed at ticket expiry so a reconnect obtains a fresh access token and fresh ticket.
- The first WebSocket message remains the existing `subscribe` envelope. In OIDC mode its incident
  and sequence must exactly equal the redeemed grant; caller-supplied values cannot widen scope.
- Demo authentication keeps the legacy header/default-principal handshake only in explicit
  non-production demo mode. Production configuration forbids demo auth and requires the ephemeral
  Valkey ticket store.
- Vite variables are embedded into the built browser bundle. Compose passes authentication, API,
  audience/client, and WebSocket settings as Docker build arguments as well as container metadata;
  changing them requires `docker compose build frontend` (or `up --build`).
- Edge proxies must redact `Sec-WebSocket-Protocol` and avoid header-level request logging. The API
  observability path records bounded outcome labels only and never records ticket values.
