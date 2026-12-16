from __future__ import annotations

from prometheus_client import REGISTRY, generate_latest

from backend.app.operational_metrics import observe_model_invocation


def test_every_dashboard_metric_has_an_application_emitter() -> None:
    exposition = generate_latest(REGISTRY).decode("utf-8")
    required = {
        "last_mile_agent_proposal_duration_seconds_bucket",
        "last_mile_agent_proposals_total",
        "last_mile_cross_provider_fallback_total",
        "last_mile_event_delivery_duration_seconds_bucket",
        "last_mile_human_gate_bypass_total",
        "last_mile_human_gate_decisions_total",
        "last_mile_model_budget_microusd_total",
        "last_mile_model_budget_overspend_total",
        "last_mile_model_invocation_duration_seconds_bucket",
        "last_mile_model_invocations_total",
        "last_mile_model_tokens_total",
        "last_mile_outbox_oldest_pending_seconds",
        "last_mile_outbox_pending_events",
        "last_mile_outbox_publish_total",
        "last_mile_safety_invariant_failures_total",
        "last_mile_safety_policy_events_total",
        "last_mile_unauthorized_remote_egress_total",
        "last_mile_websocket_events_total",
        "last_mile_workflow_dead_letter_total",
        "last_mile_workflow_retry_total",
    }
    assert all(name in exposition for name in required)


def test_metric_labels_fail_closed_on_payload_like_values() -> None:
    payload_like = "Patient Alice transcript at a private address"
    observe_model_invocation(
        provider="openai",
        model_code=payload_like,
        outcome="success",
        duration_seconds=0.01,
        token_counts={"uncached_input": 2, "output": 1},
    )

    exposition = generate_latest(REGISTRY).decode("utf-8")
    assert payload_like not in exposition
    assert 'model_code="unclassified_model"' in exposition
