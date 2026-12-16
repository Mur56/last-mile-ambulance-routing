import { describe, expect, it } from "vitest";
import type {
  RawAllocationCandidate,
  RawAnalysisResult,
  RawAssignment,
  RawCrewMission,
  RawEvent,
  RawExperimentRun,
  RawExtraction,
  RawHospital,
  RawHospitalOffer,
  RawIncidentSnapshot,
  RawIncidentSummary,
  RawLocationCandidate,
  RawProviderStatus,
  RawReadiness,
  RawRoute,
  RawSimulationStatus,
} from "./contracts";
import {
  mapAnalysisResult,
  mapCrewMission,
  mapExperimentRun,
  mapHospitalOffer,
  mapIncident,
  mapProviderAvailability,
  mapServiceHealth,
} from "./mappers";

const summary: RawIncidentSummary = {
  id: "incident-1",
  public_reference: "LMM-TEST-1",
  status: "INTAKE_ANALYZED",
  source_mode: "audio",
  scenario_id: "sim-test-1",
  version: 4,
  intake_revision: 1,
  category: null,
  urgency: null,
  created_at: "2026-08-01T10:00:00Z",
  updated_at: "2026-08-01T10:05:00Z",
};

const extraction: RawExtraction = {
  schema_version: 1,
  languages: [{ code: "mr", probability: 0.75 }],
  reported_problem_category: {
    value: "UNKNOWN_OR_AMBIGUOUS",
    confidence: 0,
    evidence_segment_ids: [],
    status: "UNKNOWN",
  },
  operational_urgency: {
    value: "UNKNOWN",
    confidence: 0.2,
    evidence_segment_ids: [2],
    status: "UNKNOWN",
  },
  age: { value: null, unit: "years", confidence: 0, evidence_segment_ids: [] },
  reported_gender: { value: "unknown", confidence: 0, evidence_segment_ids: [] },
  special_operational_needs: [],
  location_phrase: { value: "old gate", confidence: 0.4, evidence_segment_ids: [3] },
  missing_required_fields: ["urgency"],
  contradictions: [],
  clarification_questions: ["Which gate?"],
  overall_confidence: 0,
  provenance: {
    invocation_id: "invocation-1",
    selected_provider: "openai",
    provider_model: "test-model",
    provider_status: "POLICY_BLOCKED",
    fallback_used: true,
    fallback_reason: "REMOTE_POLICY_BLOCKED",
    schema_hash: "schema-hash",
    data_class: "FULLY_SYNTHETIC",
  },
};

function assignment(state = "EN_ROUTE_SCENE"): RawAssignment {
  return {
    id: "assignment-1",
    incident_id: summary.id,
    ambulance_id: "ambulance-1",
    hospital_id: "hospital-1",
    state,
    version: 2,
    acknowledged_at: "2026-08-01T10:06:00Z",
    arrived_scene_at: null,
    pickup_at: null,
    arrived_hospital_at: null,
    handoff_at: null,
    released_at: null,
    problem_code: null,
  };
}

const candidate: RawAllocationCandidate = {
  id: "candidate-1",
  ambulance_id: "ambulance-1",
  ambulance_code: "SIM-AMB-01",
  ambulance_version: 1,
  hospital_id: "hospital-1",
  hospital_code: "SIM-HOSP-01",
  hospital_name: "Fictional Hospital",
  hospital_version: 1,
  feasible: true,
  exclusion_codes: [],
  eta_to_scene_min: 7.5,
  eta_scene_to_hospital_min: 11.25,
  total_response_cost: 24.125,
  components: { coverage_penalty: 2 },
  rank: 1,
};

function route(leg: "A" | "B", version: number): RawRoute {
  return {
    id: `route-${leg}`,
    incident_id: summary.id,
    assignment_id: "assignment-1",
    leg,
    version,
    provider: "GEODESIC_DEMO_FALLBACK",
    geometry: null,
    distance_m: leg === "A" ? 3_500 : 8_200,
    duration_s: leg === "A" ? 420 : 900,
    stale: false,
    reason: null,
    network_hash: "network-1",
    warning: "Development fallback route",
    created_at: "2026-08-01T10:06:00Z",
    updated_at: "2026-08-01T10:06:00Z",
  };
}

function snapshot(): RawIncidentSnapshot {
  return {
    incident: {
      ...summary,
      client_timezone: "Asia/Kolkata",
      extraction,
      confirmed_intake: null,
      scene: null,
      active_assignment_id: "assignment-1",
      active_reservation_id: null,
      last_event_sequence: 2,
      cancelled_reason: null,
    },
    assignment: assignment(),
    reservation: null,
    allocation_plan: {
      id: "plan-1",
      incident_id: summary.id,
      incident_version: 3,
      policy_version: "allocation-v1",
      solver_status: "FEASIBLE",
      candidates: [
        candidate,
        {
          ...candidate,
          id: "candidate-excluded",
          rank: null,
          feasible: false,
          exclusion_codes: ["SIMULATED_CAPACITY_UNAVAILABLE"],
          total_response_cost: 99,
        },
      ],
      selected_candidate_id: "candidate-1",
      explanation: {
        objective: "eta_scene + hospital_leg + penalties",
        human_approval_required: true,
        static_distance_warning: "Static demonstration distances only.",
      },
      duration_ms: 2,
      created_at: "2026-08-01T10:05:00Z",
    },
    routes: [route("A", 2), route("B", 1)],
    last_event_sequence: 2,
    safety_notice: "SIMULATION ONLY",
  };
}

const events: RawEvent[] = [
  {
    event_id: "event-1",
    event_type: "incident_created",
    schema_version: 1,
    aggregate_type: "incident",
    aggregate_id: summary.id,
    aggregate_sequence: 1,
    incident_id: summary.id,
    incident_sequence: 1,
    payload: { synthetic: true },
    correlation_id: "correlation-1",
    causation_id: null,
    actor: "dispatcher",
    occurred_at: "2026-08-01T10:00:00Z",
  },
  {
    event_id: "event-2",
    event_type: "dispatch_acknowledged",
    schema_version: 1,
    aggregate_type: "incident",
    aggregate_id: summary.id,
    aggregate_sequence: 2,
    incident_id: summary.id,
    incident_sequence: 2,
    payload: { assignment_id: "assignment-1" },
    correlation_id: "correlation-2",
    causation_id: null,
    actor: "crew",
    occurred_at: "2026-08-01T10:06:00Z",
  },
];

const hospital: RawHospital = {
  id: "hospital-1",
  code: "SIM-HOSP-01",
  name: "Fictional Hospital",
  status: "OPERATING",
  capabilities: ["SIM_ED"],
  simulated_capacity: {
    total_units: 5,
    available_units: 2,
    held_units: 1,
    reserved_units: 2,
    observed_at: "2026-08-01T10:00:00Z",
  },
  version: 3,
  fictional: true,
};

describe("canonical API mappers", () => {
  it("maps incident snapshots, evidence, costs, route legs, and newest-first events", () => {
    const locationCandidate: RawLocationCandidate = {
      id: "scene-1",
      display_label: "Fictional scene, Mumbai",
      latitude: 19,
      longitude: 72.8,
      feature_type: "synthetic_landmark",
      score: 0.91,
      bounds_result: "IN_BOUNDS",
      provenance: "FICTIONAL_GAZETTEER",
    };
    const mapped = mapIncident(summary, snapshot(), events, [locationCandidate]);

    expect(mapped.sourceMode).toBe("SYNTHETIC_AUDIO");
    expect(mapped.currentIntake.confidence).toBe(0);
    expect(mapped.currentIntake.fields[0]).toMatchObject({
      confidence: 0,
      status: "needs_review",
      evidence: "No evidence segment was linked.",
    });
    expect(mapped.currentIntake.modelLabel).toMatch(/deterministic baseline used/);
    expect(mapped.allocationCandidates[0]).toMatchObject({
      id: "candidate-1",
      jointCost: 24.125,
      selected: true,
      ambulanceId: "ambulance-1",
      ambulanceVersion: 1,
      hospitalId: "hospital-1",
      hospitalVersion: 1,
    });
    expect(mapped.allocationCandidates[1]).toMatchObject({ rank: null, feasible: false });
    expect(mapped.routes).toMatchObject([
      { leg: "TO_SCENE", status: "active", provider: "GEODESIC_DEMO_FALLBACK" },
      { leg: "TO_HOSPITAL", status: "preview", provider: "GEODESIC_DEMO_FALLBACK" },
    ]);
    expect(mapped.timeline.map((event) => event.id)).toEqual(["event-2", "event-1"]);
    expect(mapped).toMatchObject({
      aggregateStatus: "INTAKE_ANALYZED",
      assignment: { id: "assignment-1", version: 2, state: "EN_ROUTE_SCENE" },
      allocationPlan: { id: "plan-1", incidentVersion: 3, solverStatus: "FEASIBLE" },
      locationCandidates: [
        { id: "scene-1", displayLabel: "Fictional scene, Mumbai", score: 0.91 },
      ],
    });
  });

  it("handles a draft snapshot with every optional operational object absent", () => {
    const empty = snapshot();
    empty.incident = {
      ...empty.incident,
      status: "DRAFT",
      extraction: null,
      active_assignment_id: null,
      intake_revision: 0,
    };
    empty.assignment = null;
    empty.reservation = null;
    empty.allocation_plan = null;
    empty.routes = [];

    const mapped = mapIncident({ ...summary, intake_revision: 0 }, empty, []);
    expect(mapped.status).toBe("DRAFT");
    expect(mapped.currentIntake.revision).toBe(0);
    expect(mapped.currentIntake.transcript).toMatch(/intentionally omitted/);
    expect(mapped.assignedAmbulance).toBeNull();
    expect(mapped.allocationCandidates).toEqual([]);
  });

  it("maps hospital capacity and versioned checklist state without inventing ETA", () => {
    const offer: RawHospitalOffer = {
      id: "reservation-1",
      incident_id: summary.id,
      hospital_id: hospital.id,
      assignment_id: "assignment-1",
      state: "HELD",
      resource_code: "SIM_ED",
      units: 1,
      expires_at: "2026-08-01T10:20:00Z",
      held_at: "2026-08-01T10:07:00Z",
      accepted_at: null,
      released_at: null,
      reason_code: null,
      version: 2,
      hospital,
      incident: {
        id: summary.id,
        public_reference: summary.public_reference,
        category: "GENERAL_EMERGENCY",
        urgency: "P2",
        location_area: "Fictional scene",
      },
      assignment_state: "DISPATCHED",
      privacy_minimized: true,
      checklist_items: [
        {
          id: "checklist-1",
          reservation_id: "reservation-1",
          hospital_id: hospital.id,
          item_code: "PREALERT_CHANNEL_READY",
          acknowledged: false,
          reason_code: null,
          acknowledged_by: null,
          acknowledged_at: null,
          version: 4,
        },
      ],
    };
    expect(mapHospitalOffer(offer)).toMatchObject({
      status: "HELD",
      etaMinutes: null,
      readinessItems: [
        {
          id: "checklist-1",
          label: "Prealert Channel Ready",
          acknowledged: false,
          version: 4,
        },
      ],
      capacity: { available: 2, held: 1, total: 5 },
      incidentId: summary.id,
      assignmentId: "assignment-1",
      assignmentState: "DISPATCHED",
    });
  });

  it("maps the nested crew mission and canonical A/B routes", () => {
    const raw: RawCrewMission = {
      assignment: assignment("DISPATCHED"),
      incident: {
        id: summary.id,
        public_reference: summary.public_reference,
        urgency: "P1",
        category: "GENERAL_EMERGENCY",
        scene: {
          label: "Fictional scene",
          latitude: 19,
          longitude: 72.8,
          candidate_id: "scene-1",
          source: "FICTIONAL_GAZETTEER",
        },
        medical_disclaimer: "Simulation only",
      },
      ambulance: {
        id: "ambulance-1",
        code: "SIM-AMB-01",
        vehicle_type: "ALS",
        status: "ASSIGNED",
        capabilities: ["ALS"],
        home_zone: "CENTRAL",
        telemetry_at: "2026-08-01T10:09:30Z",
        version: 1,
        current_assignment_id: "assignment-1",
        fictional: true,
      },
      hospital,
      reservation_state: "ACCEPTED",
      routes: [route("A", 2), route("B", 1)],
    };
    const mapped = mapCrewMission(raw, new Date("2026-08-01T10:10:00Z"));
    expect(mapped).toMatchObject({
      status: "AWAITING_DRIVER_ACK",
      routeVersion: 2,
      connection: "online",
      assignmentVersion: 2,
      reservationStatus: "ACCEPTED",
      sceneLatitude: 19,
      sceneLongitude: 72.8,
    });
    expect(mapCrewMission(null)).toBeNull();
  });

  it("maps experiments as provider-neutral demonstration results", () => {
    const run: RawExperimentRun = {
      id: "run-1",
      experiment_type: "intake",
      seed: 42,
      repetitions: 100,
      status: "COMPLETED",
      manifest_hash: "hash",
      metrics: {
        macro_f1: 0.81,
        status: "DEMONSTRATION_METRICS_NOT_EMPIRICAL_RESULTS",
      },
      participant_free: true,
      created_at: "2026-08-01T10:00:00Z",
      completed_at: "2026-08-01T10:01:00Z",
    };
    expect(mapExperimentRun(run)).toMatchObject({
      provider: "none",
      locality: "NOT_APPLICABLE",
      status: "complete",
      progress: 100,
      result: "0.81 - demonstration/placeholder only",
      participantFree: true,
    });
    expect(mapExperimentRun({ ...run, participant_free: false }).participantFree).toBe(false);
  });

  it("maps provider and health envelopes without fabricating readiness", () => {
    const providers: RawProviderStatus = {
      selected_provider: "openai",
      allowed_providers: ["openai", "ollama"],
      providers: [
        {
          provider: "openai",
          ready: false,
          selected: true,
          local: false,
          model: "test-model",
          reason_code: "SECRET_NOT_CONFIGURED",
        },
      ],
      automatic_cross_provider_fallback: false,
      fallback: "deterministic_baseline_only",
      remote_data_policy: "fully-synthetic-only-v1",
    };
    expect(mapProviderAvailability(providers)[0]).toMatchObject({
      id: "openai",
      locality: "REMOTE",
      ready: false,
      selected: true,
      latencyLabel: "Secret Not Configured",
    });
    expect(
      mapProviderAvailability({ ...providers, automatic_cross_provider_fallback: true })[0],
    ).toMatchObject({
      ready: false,
      latencyLabel: "Unsupported automatic cross-provider fallback policy",
    });

    const readiness: RawReadiness = {
      ready: false,
      database: { ready: false, reason_code: "DB_DOWN" },
      selected_provider: providers.providers[0]!,
      deterministic_fallback_ready: true,
      external_model_required_for_liveness: false,
      config: {},
    };
    const simulation: RawSimulationStatus = {
      running: false,
      step: 0,
      priority_enabled: false,
      network_hash: "network-1",
      traffic_health: "STOPPED",
      seed: 42,
      active_priority_requests: 0,
      mode: "SYNTHETIC_DIGITAL_TWIN",
      real_signals_connected: false,
      version: 1,
    };
    expect(mapServiceHealth(readiness, simulation, "2026-08-01T10:10:00Z")).toEqual({
      api: "degraded",
      events: "degraded",
      simulation: "degraded",
      updatedAt: "2026-08-01T10:10:00Z",
    });
  });

  it("preserves synchronous analysis status and deterministic fallback flags", () => {
    const raw: RawAnalysisResult = {
      incident_id: summary.id,
      incident_version: 5,
      intake_revision: 1,
      selected_provider: "openai",
      provider_status: "POLICY_BLOCKED",
      fallback_used: true,
      fallback_reason: "REMOTE_POLICY_BLOCKED",
      extraction,
      requires_human_confirmation: true,
    };
    expect(mapAnalysisResult(raw)).toEqual({
      incidentId: summary.id,
      incidentVersion: 5,
      provider: "openai",
      intakeRevision: 1,
      providerStatus: "POLICY_BLOCKED",
      fallbackUsed: true,
      fallbackReason: "REMOTE_POLICY_BLOCKED",
      requiresHumanConfirmation: true,
      fixture: false,
    });
  });
});
