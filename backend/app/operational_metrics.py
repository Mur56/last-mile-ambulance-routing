"""Low-cardinality Prometheus metrics at reviewed operational boundaries."""

from __future__ import annotations

from collections.abc import Mapping

from opentelemetry import trace
from prometheus_client import Counter, Gauge, Histogram

from backend.app.observability import safe_code

MODEL_INVOCATIONS = Counter(
    "last_mile_model_invocations_total",
    "Logical intake model invocations, including policy-blocked outcomes.",
    ["provider", "model_code", "outcome"],
)
MODEL_INVOCATION_DURATION = Histogram(
    "last_mile_model_invocation_duration_seconds",
    "Logical model invocation duration.",
    ["provider"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60),
)
MODEL_TOKENS = Counter(
    "last_mile_model_tokens_total",
    "Provider-reported model tokens by bounded category.",
    ["provider", "category"],
)
MODEL_BUDGET = Counter(
    "last_mile_model_budget_microusd_total",
    "OpenAI budget ledger movements in micro-US-dollars.",
    ["provider", "action"],
)
MODEL_BUDGET_OVERSPEND = Counter(
    "last_mile_model_budget_overspend_total",
    "Budget settlements that exceeded their atomic reservation.",
)
CROSS_PROVIDER_FALLBACK = Counter(
    "last_mile_cross_provider_fallback_total",
    "Detected automatic cross-provider fallback attempts.",
)
UNAUTHORIZED_REMOTE_EGRESS = Counter(
    "last_mile_unauthorized_remote_egress_total",
    "Detected remote destinations outside configured allow-lists.",
)

AGENT_PROPOSALS = Counter(
    "last_mile_agent_proposals_total",
    "Deterministic proposal-only agent outcomes.",
    ["agent", "outcome"],
)
AGENT_PROPOSAL_DURATION = Histogram(
    "last_mile_agent_proposal_duration_seconds",
    "Proposal-only agent processing and persistence duration.",
    ["agent"],
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2),
)
HUMAN_GATE_DECISIONS = Counter(
    "last_mile_human_gate_decisions_total",
    "Audited human-gate decisions.",
    ["gate", "decision"],
)
HUMAN_GATE_BYPASS = Counter(
    "last_mile_human_gate_bypass_total",
    "Proposals detected attempting to bypass a mandatory human gate.",
)
SAFETY_INVARIANT_FAILURES = Counter(
    "last_mile_safety_invariant_failures_total",
    "Hard workflow safety invariant failures.",
)
SAFETY_POLICY_EVENTS = Counter(
    "last_mile_safety_policy_events_total",
    "Fail-closed safety policy outcomes by bounded reason code.",
    ["error_code", "outcome"],
)

OUTBOX_PENDING = Gauge(
    "last_mile_outbox_pending_events",
    "Current pending transactional-outbox rows.",
)
OUTBOX_OLDEST_PENDING = Gauge(
    "last_mile_outbox_oldest_pending_seconds",
    "Age in seconds of the oldest pending outbox row.",
)
OUTBOX_PUBLISH = Counter(
    "last_mile_outbox_publish_total",
    "Valkey outbox publication attempts.",
    ["result"],
)
EVENT_DELIVERY_DURATION = Histogram(
    "last_mile_event_delivery_duration_seconds",
    "Committed-domain-event to Valkey publication duration.",
    ["transport"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60),
)
WORKFLOW_RETRY = Counter(
    "last_mile_workflow_retry_total",
    "Bounded workflow retry attempts.",
    ["operation"],
)
WORKFLOW_DEAD_LETTER = Counter(
    "last_mile_workflow_dead_letter_total",
    "Workflow items transferred to explicit manual review after retry exhaustion.",
    ["operation"],
)
WEBSOCKET_EVENTS = Counter(
    "last_mile_websocket_events_total",
    "WebSocket protocol actions without incident or connection identifiers.",
    ["action"],
)

# Export explicit zero-valued safety series. An absent time series must not be
# mistaken for a successfully operating detector in dashboards or alerts.
for metric in (
    MODEL_BUDGET_OVERSPEND,
    CROSS_PROVIDER_FALLBACK,
    UNAUTHORIZED_REMOTE_EGRESS,
    HUMAN_GATE_BYPASS,
    SAFETY_INVARIANT_FAILURES,
):
    metric.inc(0)
SAFETY_POLICY_EVENTS.labels(error_code="none", outcome="none").inc(0)
WORKFLOW_RETRY.labels(operation="none").inc(0)
WORKFLOW_DEAD_LETTER.labels(operation="none").inc(0)
WEBSOCKET_EVENTS.labels(action="none").inc(0)
OUTBOX_PUBLISH.labels(result="published").inc(0)
OUTBOX_PUBLISH.labels(result="failed").inc(0)
EVENT_DELIVERY_DURATION.labels(transport="valkey_streams")
MODEL_INVOCATION_DURATION.labels(provider="none")
AGENT_PROPOSAL_DURATION.labels(agent="none")
OUTBOX_PENDING.set(0)
OUTBOX_OLDEST_PENDING.set(0)


def observe_model_invocation(
    *,
    provider: str,
    model_code: str,
    outcome: str,
    duration_seconds: float,
    token_counts: Mapping[str, int],
) -> None:
    provider_code = safe_code(provider)
    model = safe_code(model_code, fallback="unclassified_model")
    outcome_code = safe_code(outcome)
    MODEL_INVOCATIONS.labels(provider_code, model, outcome_code).inc()
    MODEL_INVOCATION_DURATION.labels(provider_code).observe(max(0.0, duration_seconds))
    allowed_categories = {
        "uncached_input",
        "cached_read_input",
        "cache_write_input",
        "output",
        "reasoning_output",
    }
    for category, amount in token_counts.items():
        if category in allowed_categories and amount >= 0:
            MODEL_TOKENS.labels(provider_code, category).inc(amount)
    span = trace.get_current_span()
    if span.is_recording():
        span.set_attribute("last_mile.provider", provider_code)
        span.set_attribute("last_mile.model_code", model)
        span.set_attribute("last_mile.outcome", outcome_code)


def observe_agent_proposal(*, agent: str, outcome: str, duration_seconds: float) -> None:
    agent_code = safe_code(agent)
    outcome_code = safe_code(outcome)
    AGENT_PROPOSALS.labels(agent_code, outcome_code).inc()
    AGENT_PROPOSAL_DURATION.labels(agent_code).observe(max(0.0, duration_seconds))


def observe_human_gate(*, gate: str, decision: str) -> None:
    HUMAN_GATE_DECISIONS.labels(safe_code(gate), safe_code(decision)).inc()


def observe_safety_policy(*, reason_code: str, outcome: str) -> None:
    SAFETY_POLICY_EVENTS.labels(safe_code(reason_code), safe_code(outcome)).inc()


def observe_websocket(action: str) -> None:
    WEBSOCKET_EVENTS.labels(safe_code(action)).inc()
