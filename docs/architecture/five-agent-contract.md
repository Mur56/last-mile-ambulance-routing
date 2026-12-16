# Five-agent contract

Exactly five components are decision agents. A fixed registry rejects any other count or any agent
that exposes execution capability. The API, proposal runtime, workflow coordinator, deterministic
safety kernel, human gates, timers, database, and simulators are infrastructure—not additional
agents.

## Prompt and policy artifacts

The five reviewed agent prompt/policy cards are versioned under
`config/agent-prompts/v1/`. `backend/app/agent_prompts/catalog.py` rejects missing files, path
escape, placeholder drift, non-UTF-8 content, or a SHA-256 mismatch. The runtime manifest and every
persisted proposal expose the relevant prompt version/hash/path.

These files do not turn all five agents into LLMs. The executable decision policy for allocation,
hospital negotiation, mobility, and traffic priority remains deterministic. Their prompt cards are
reviewable governance artifacts for a future advisory adapter and are recorded with
`executed_by_model=false`. Only Agent 1's structured-extraction tool may invoke OpenAI or Ollama;
both providers use the same separately pinned
`config/extraction-prompts/v1/intake-structured-extraction.md`, after which deterministic validation
and a human gate still apply.

| Agent | Executable class | Observation/belief | Proposal only | Human/safety boundary | Current evidence |
|---|---|---|---|---|---|
| 1. Intake and Uncertainty | `IntakeUncertaintyAgent` | structured extraction, field confidence, evidence, location candidates | confirmable intake or clarification/abstention | dispatcher confirms critical fields and location; no default coordinate | unit/runtime/HTTP tests cover unresolved location, persistence, and gate role |
| 2. Joint Resource Allocation | `JointResourceAllocationAgent` | incident need, ambulance–hospital pair snapshots, weights/versions | ranked feasible pair plan with exclusions | hard filters precede ranking; dispatcher commits dispatch | unit tests cover deterministic hard filtering/ranking |
| 3. Hospital Negotiation and Readiness | `HospitalNegotiationReadinessAgent` | reservation state, response, expiry, readiness items | hold/accept/reject/withdraw intent | hospital user owns acceptance; acceptance cannot bypass hold | unit tests cover hold/accept and accepted TTL behavior |
| 4. Two-Leg Mobility | `TwoLegMobilityAgent` | assignment phase, scene/destination, route staleness | leg-A/leg-B/replan/wait intent | pickup and destination gates protect leg B; crew confirms phases | unit tests cover leg-B denial before pickup |
| 5. Traffic Priority and Coordination | `TrafficPriorityCoordinationAgent` | simulation flag, eligibility, policy/topology/safety state | request/suppress/restore intent | deterministic signal kernel; SUMO-only; kill switch and restoration | unit tests cover non-simulation suppression and signal state rules |

## Shared proposal envelope

Each agent returns a typed `ProposedAction` containing agent identity, incident/version, action,
payload, confidence, reason codes, evidence references, policy/config versions, timestamp, and human
gate ownership. It does not contain a database session, credential, callable tool, or hidden
chain-of-thought. `AgentRuntimeService` serializes bounded values, hashes the content, derives an
idempotent proposal key, and stores the proposal plus provenance in `agent_decisions`. Applicable
gate identity/state/actor/reason/version are stored with it, and a human decision also creates an
auditable decision record.

The workflow coordinator may:

- deny a proposal through a deterministic safety verdict;
- open a version- and role-bound human gate;
- emit a command intent after rechecking approval and safety;
- move to manual review on unverifiable compensation; or
- drive an ordered cancellation saga.

A command intent is not a committed side effect. Changing a gate to `APPROVED` now atomically
creates an `AUTHORIZED` durable command but never executes it. A separate authenticated commit call
locks the incident, decision, checkpoint, and command; re-runs the deterministic safety kernel;
verifies the approved gate and expected version; then advances only the incident orchestration
version and writes a domain event/outbox record. The five agent classes still have no database or
actuator capability.

The current command handler deliberately has `ORCHESTRATION_STATE_ONLY` effect scope. It does not
yet translate an intake/allocation/hospital/route/signal command into the corresponding operational
aggregate transition. This is safer than claiming that a recorded command dispatched an ambulance
or changed a signal when it did not.

## Current integration status

The exactly-five registry, typed agents, deterministic observations, bounded serialization,
SQL-persisted proposals, version/role-bound human gates, object-scope checks, idempotent replay, and
proposal/gate REST endpoints are `IMPLEMENTED` reference behavior. The same is now true for the
deterministic safety kernel, compact `workflow_checkpoints`, `workflow_commands`, gate-expiry and
command-watchdog timers, separate idempotent command commit, startup timer recovery, and typed
workflow events through the transactional outbox. A unit integration scenario takes all five named
agents through proposal, safety evaluation, role-correct gate approval, durable authorization, and
separate commit. Denial, timeout, restart recovery, and duplicate-commit behavior are also tested.
`scripts/smoke_agent_workflow.py` exposes the same five-owner trace as a network-free viva smoke and
reports checkpoint, command, timer, event, and outbox terminal evidence.

The normal dispatcher/hospital/crew REST workflow still invokes application-service commands
directly; the new orchestration commit does not yet call those business handlers. Therefore a
release-grade `M4` claim still requires:

- linking observed operational transitions to proposal, validation, gate, and commit IDs without
  granting an agent direct write capability;
- typed event consumers and reconciliation from Valkey back to PostgreSQL authority;
- mapping each authorized command to exactly one domain-handler transaction;
- LangGraph PostgreSQL checkpoints, durable tool tasks, leased timer workers, and process-kill tests
  against PostgreSQL rather than only restart reconstruction from compact SQL checkpoints;
- role-UI proposal review/interrupt/resume rather than only generic operational controls; and
- complete monolith/ablation/fault/recovery experiments under the registered protocol.

Accurate wording is: “exactly five proposal-only agents, durable proposal records, and audited human
gates are implemented and tested; approved proposals do not auto-execute.” It is not accurate to say
that an autonomous or distributed five-agent system has been validated.
