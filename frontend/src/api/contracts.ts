import type { ExtractionProvider } from "../types";

export interface CollectionEnvelope<T> {
  items: T[];
}

export interface RawIncidentSummary {
  id: string;
  public_reference: string;
  status: string;
  source_mode: string;
  scenario_id: string;
  version: number;
  intake_revision: number;
  category: string | null;
  urgency: string | null;
  created_at: string;
  updated_at: string;
}

export interface RawEvidenceField<T> {
  value: T;
  confidence: number;
  evidence_segment_ids: number[];
  status?: string;
}

export interface RawExtraction {
  schema_version: number;
  languages: Array<{ code: string; probability: number }>;
  reported_problem_category: RawEvidenceField<string>;
  operational_urgency: RawEvidenceField<string>;
  age: RawEvidenceField<number | null> & { unit: string };
  reported_gender: RawEvidenceField<string>;
  special_operational_needs: string[];
  location_phrase: RawEvidenceField<string>;
  missing_required_fields: string[];
  contradictions: string[];
  clarification_questions: string[];
  overall_confidence: number;
  provenance?: {
    invocation_id: string;
    selected_provider: string;
    provider_model: string;
    provider_status: string;
    fallback_used: boolean;
    fallback_reason: string | null;
    schema_hash: string;
    data_class: string;
  };
}

export interface RawConfirmedIntake {
  category: string;
  urgency: string;
  location: {
    label: string;
    latitude: number;
    longitude: number;
    candidate_id: string | null;
    source: string;
  };
  confirmed_by?: string;
  confirmed_at?: string;
  reason_code?: string;
  medical_disclaimer?: string;
}

export interface RawIncidentDetail extends RawIncidentSummary {
  client_timezone: string;
  extraction: RawExtraction | null;
  confirmed_intake: RawConfirmedIntake | null;
  scene: { type: "Point"; coordinates: [number, number] } | null;
  active_assignment_id: string | null;
  active_reservation_id: string | null;
  last_event_sequence: number;
  cancelled_reason: string | null;
}

export interface RawAssignment {
  id: string;
  incident_id: string;
  ambulance_id: string;
  hospital_id: string;
  state: string;
  version: number;
  acknowledged_at: string | null;
  arrived_scene_at: string | null;
  pickup_at: string | null;
  arrived_hospital_at: string | null;
  handoff_at: string | null;
  released_at: string | null;
  problem_code: string | null;
}

export interface RawReservation {
  id: string;
  incident_id: string;
  hospital_id: string;
  assignment_id: string;
  state: string;
  resource_code: string;
  units: number;
  expires_at: string;
  held_at: string | null;
  accepted_at: string | null;
  released_at: string | null;
  reason_code: string | null;
  version: number;
}

export interface RawAllocationCandidate {
  id: string;
  ambulance_id: string;
  ambulance_code: string;
  ambulance_version: number;
  hospital_id: string;
  hospital_code: string;
  hospital_name: string;
  hospital_version: number;
  feasible: boolean;
  exclusion_codes: string[];
  eta_to_scene_min: number;
  eta_scene_to_hospital_min: number;
  total_response_cost: number;
  components: Record<string, number>;
  rank: number | null;
}

export interface RawAllocationPlan {
  id: string;
  incident_id: string;
  incident_version: number;
  policy_version: string;
  solver_status: string;
  candidates: RawAllocationCandidate[];
  selected_candidate_id: string | null;
  explanation: Record<string, unknown>;
  duration_ms: number;
  created_at: string;
}

export interface RawRoute {
  id: string;
  incident_id: string;
  assignment_id: string;
  leg: string;
  version: number;
  provider: string;
  geometry: unknown;
  distance_m: number;
  duration_s: number;
  stale: boolean;
  reason: string | null;
  network_hash: string;
  warning: string | null;
  created_at: string;
  updated_at: string;
}

export interface RawEvent {
  event_id: string;
  event_type: string;
  schema_version: number;
  aggregate_type: string;
  aggregate_id: string;
  aggregate_sequence: number;
  incident_id: string;
  incident_sequence: number;
  payload: Record<string, unknown>;
  correlation_id: string;
  causation_id: string | null;
  actor: string;
  occurred_at: string;
}

export interface RawIncidentSnapshot {
  incident: RawIncidentDetail;
  assignment: RawAssignment | null;
  reservation: RawReservation | null;
  allocation_plan: RawAllocationPlan | null;
  routes: RawRoute[];
  last_event_sequence: number;
  safety_notice: string;
}

export interface RawHospital {
  id: string;
  code: string;
  name: string;
  status: string;
  capabilities: string[];
  simulated_capacity: {
    total_units: number;
    available_units: number;
    held_units: number;
    reserved_units: number;
    observed_at: string;
  };
  version: number;
  fictional: boolean;
}

export interface RawHospitalOffer extends RawReservation {
  hospital: RawHospital;
  incident: {
    id: string;
    public_reference: string;
    category: string | null;
    urgency: string | null;
    location_area: string | null;
  };
  assignment_state: string;
  privacy_minimized: boolean;
  checklist_items?: RawHospitalChecklistItem[];
}

export interface RawHospitalChecklistItem {
  id: string;
  reservation_id: string;
  hospital_id: string;
  item_code: string;
  acknowledged: boolean;
  reason_code: string | null;
  acknowledged_by: string | null;
  acknowledged_at: string | null;
  version: number;
}

export interface RawAmbulance {
  id: string;
  code: string;
  vehicle_type: string;
  status: string;
  capabilities: string[];
  home_zone: string;
  telemetry_at: string | null;
  version: number;
  current_assignment_id: string | null;
  fictional: boolean;
  location?: { type: "Point"; coordinates: [number, number] };
}

export interface RawLocationCandidate {
  id: string;
  display_label: string;
  latitude: number;
  longitude: number;
  feature_type: string;
  score: number;
  bounds_result: string;
  provenance: string;
}

export interface RawCrewMission {
  assignment: RawAssignment;
  incident: {
    id: string;
    public_reference: string;
    urgency: string | null;
    category: string | null;
    scene: RawConfirmedIntake["location"] | null;
    medical_disclaimer: string;
  };
  ambulance: RawAmbulance;
  hospital: RawHospital;
  reservation_state: string | null;
  routes: RawRoute[];
}

export interface RawExperimentRun {
  id: string;
  experiment_type: string;
  seed: number;
  repetitions: number;
  status: string;
  manifest_hash: string;
  metrics: Record<string, unknown> | null;
  participant_free: boolean;
  created_at: string;
  completed_at: string | null;
}

export interface RawProviderReadiness {
  provider: ExtractionProvider;
  ready: boolean;
  selected: boolean;
  local: boolean;
  model: string;
  reason_code: string | null;
}

export interface RawProviderStatus {
  selected_provider: ExtractionProvider;
  allowed_providers: ExtractionProvider[];
  providers: RawProviderReadiness[];
  automatic_cross_provider_fallback: boolean;
  fallback: string;
  remote_data_policy: string;
}

export interface RawReadiness {
  ready: boolean;
  database: { ready: boolean; reason_code: string | null };
  selected_provider: RawProviderReadiness;
  deterministic_fallback_ready: boolean;
  external_model_required_for_liveness: boolean;
  config: Record<string, unknown>;
}

export interface RawSimulationStatus {
  running: boolean;
  step: number;
  priority_enabled: boolean;
  network_hash: string;
  traffic_health: string;
  seed: number;
  active_priority_requests: number;
  mode: string;
  real_signals_connected: boolean;
  version: number;
}

export interface RawAnalysisResult {
  incident_id: string;
  incident_version: number;
  intake_revision: number;
  selected_provider: ExtractionProvider;
  provider_status: string;
  fallback_used: boolean;
  fallback_reason: string | null;
  extraction: RawExtraction;
  requires_human_confirmation: boolean;
}
