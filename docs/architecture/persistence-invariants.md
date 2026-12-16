# Persistence invariants

The PostgreSQL schema, not a process-local check, is the final authority for
assignment and event-stream correctness. Application checks provide stable
conflict responses and keep SQLite development tests representative; they do
not replace database constraints.

## Active assignments

Assignment history is retained. `RELEASED`, `CANCELLED`, and
`HANDOFF_COMPLETE` are terminal states; every other state is active.
PostgreSQL partial unique indexes enforce:

- at most one active assignment for an incident; and
- at most one active assignment for an ambulance.

The former global uniqueness of `assignments.incident_id` was removed, so an
authorized release followed by manual-gate resolution can create a new
assignment without deleting the prior record. Dispatch and manual-assignment
commands also query active history under the already-locked incident and
ambulance rows. This catches stale denormalized pointers with a stable `409`
before an index conflict.

The migration refuses to create either partial index if duplicate active rows
already exist. It never guesses which operational assignment should survive.

## Domain-event ordering

Two independent orderings are durable:

- `(incident_id, incident_sequence)` orders all events visible in an incident;
- `(aggregate_type, aggregate_id, aggregate_sequence)` orders state changes
  for one aggregate and is unique.

Incident aggregate events use the locked incident's next event sequence.
Entity aggregates use their entity version. Audio finalization records
`audio_finalized` against the audio session and `transcript_finalized` against
the created transcript at sequence 1. The transcript event carries the audio
event as `causation_id` and inherits its `correlation_id`; valid HTTP request
correlation UUIDs are task-locally propagated to mutation events.

Migration `d7f3a9c1e205` normalizes historical incident aggregate sequences and
rebinds legacy transcript-finalized events before adding the unique constraint.
It aborts if any other duplicate remains.

## Fail-closed simulation seed

Seeded and migrated `system_state.simulation` rows start with `running=false`,
`priority_enabled=false`, and `controller_configured=false`. Priority requests
remain `BLOCKED` unless all three flags are explicitly true. Installing SUMO
artifacts alone does not enable a controller.

## Verification

SQLite integration tests cover stale-state guards, release then re-dispatch,
event identity/order, causal correlation, and fail-closed seed state. The
opt-in PostgreSQL test races independent transactions against both partial
indexes and verifies reuse after release:

```powershell
$env:LAST_MILE_POSTGRES_TEST_URL = '<disposable postgresql+asyncpg URL>'
$env:LAST_MILE_POSTGRES_TEST_ACK = 'local-disposable'
python -m pytest backend/tests/integration/test_postgres_assignment_invariants.py -q
```

The test uses UUID-scoped fictional fixtures and removes them in a `finally`
block. Run it only against a migrated, disposable local database.
