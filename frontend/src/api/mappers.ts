import type {
  AnalysisResult,
  AllocationCandidate,
  CrewMission,
  ExperimentRun,
  ExtractionProvider,
  HospitalOffer,
  Incident,
  IncidentStatus,
  IntakeField,
  IntakeRevision,
  LocationCandidate,
  ProviderAvailability,
  ReservationStatus,
  RouteLeg,
  ServiceHealth,
  TimelineEvent,
  Urgency,
} from "../types";
import type {
  RawAnalysisResult,
  RawAllocationCandidate,
  RawCrewMission,
  RawEvent,
  RawExperimentRun,
  RawExtraction,
  RawHospitalOffer,
  RawIncidentSnapshot,
  RawIncidentSummary,
  RawLocationCandidate,
  RawProviderStatus,
  RawReadiness,
  RawRoute,
  RawSimulationStatus,
} from "./contracts";

const INCIDENT_STATUSES = new Set<IncidentStatus>([
  "DRAFT",
  "INTAKE_READY",
  "INTAKE_ANALYZED",
  "CONFIRMED",
  "AWAITING_DISPATCH",
  "DISPATCHED",
  "EN_ROUTE_SCENE",
  "CLARIFICATION_REQUIRED",
  "DISPATCH_APPROVAL_REQUIRED",
  "AWAITING_DRIVER_ACK",
  "EN_ROUTE_TO_SCENE",
  "AT_SCENE",
  "DESTINATION_REQUIRED",
  "READY_FOR_TRANSPORT",
  "TRANSPORTING",
  "ARRIVED_HOSPITAL",
  "HANDOFF_COMPLETE",
  "MANUAL_INTERVENTION",
  "CANCELLED",
  "CLOSED",
]);

const RESERVATION_STATUSES = new Set<ReservationStatus>([
  "PROPOSED",
  "HELD",
  "ACCEPTED",
  "REJECTED",
  "EXPIRED",
  "WITHDRAWN",
  "RELEASED",
]);

const LANGUAGE_LABELS: Record<string, string> = {
  en: "English",
  hi: "Hindi",
  mr: "Marathi",
  mixed: "Mixed",
  unknown: "Unknown",
};

function humanize(value: string): string {
  return value
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/(^|\s)\S/g, (letter) => letter.toUpperCase());
}

function mapUrgency(value: string | null | undefined): Urgency {
  return value === "P1" || value === "P2" || value === "P3" ? value : "UNKNOWN";
}

function mapIncidentStatus(value: string): IncidentStatus {
  return INCIDENT_STATUSES.has(value as IncidentStatus)
    ? (value as IncidentStatus)
    : "MANUAL_INTERVENTION";
}

function mapReservationStatus(value: string | null | undefined): ReservationStatus | null {
  return value && RESERVATION_STATUSES.has(value as ReservationStatus)
    ? (value as ReservationStatus)
    : null;
}

function isExtractionProvider(value: string | undefined): value is ExtractionProvider {
  return value === "openai" || value === "ollama";
}

function evidenceLabel(segmentIds: number[]): string {
  return segmentIds.length
    ? `Evidence segment${segmentIds.length === 1 ? "" : "s"}: ${segmentIds.join(", ")}`
    : "No evidence segment was linked.";
}

function intakeField(
  label: string,
  value: string,
  confidence: number | null,
  evidenceSegmentIds: number[],
  extractionStatus: string | undefined,
  confirmed: boolean,
): IntakeField {
  return {
    label,
    value,
    confidence,
    status: confirmed
      ? "confirmed"
      : extractionStatus === "UNKNOWN"
        ? "needs_review"
        : "proposed",
    evidence: evidenceLabel(evidenceSegmentIds),
  };
}

function emptyIntake(raw: RawIncidentSummary): IntakeRevision {
  return {
    revision: raw.intake_revision,
    provider: "manual",
    locality: "MANUAL",
    modelLabel: "No extraction recorded",
    transcript: "Transcript text is intentionally omitted from this read model.",
    languages: ["Not analyzed"],
    confidence: null,
    fields: [
      intakeField("Scenario category", raw.category ?? "Unknown", null, [], "UNKNOWN", false),
      intakeField("Operational urgency", raw.urgency ?? "Unknown", null, [], "UNKNOWN", false),
      intakeField("Scene", "Unresolved", null, [], "UNKNOWN", false),
    ],
    createdAt: raw.updated_at,
  };
}

function mapIntake(snapshot: RawIncidentSnapshot): IntakeRevision {
  const raw = snapshot.incident;
  const extraction = raw.extraction;
  if (!extraction) return emptyIntake(raw);

  const confirmed = raw.confirmed_intake;
  const provenance = extraction.provenance;
  const selectedProvider = provenance?.selected_provider;
  const provider = isExtractionProvider(selectedProvider)
    ? selectedProvider
    : "rule";
  const locality = provider === "openai" ? "REMOTE" : "LOCAL";
  const fallbackLabel = provenance?.fallback_used ? " - deterministic baseline used" : "";
  const modelLabel = provenance
    ? `${provenance.provider_model} - ${provenance.provider_status}${fallbackLabel}`
    : "Extraction provenance unavailable";

  const fields: IntakeField[] = [
    intakeField(
      "Scenario category",
      confirmed?.category ?? extraction.reported_problem_category.value,
      extraction.reported_problem_category.confidence,
      extraction.reported_problem_category.evidence_segment_ids,
      extraction.reported_problem_category.status,
      Boolean(confirmed),
    ),
    intakeField(
      "Operational urgency",
      confirmed?.urgency ?? extraction.operational_urgency.value,
      extraction.operational_urgency.confidence,
      extraction.operational_urgency.evidence_segment_ids,
      extraction.operational_urgency.status,
      Boolean(confirmed),
    ),
    intakeField(
      "Age",
      extraction.age.value === null ? "Unknown" : `${extraction.age.value} years`,
      extraction.age.confidence,
      extraction.age.evidence_segment_ids,
      extraction.age.value === null ? "UNKNOWN" : "PROPOSED",
      false,
    ),
    intakeField(
      "Reported gender",
      extraction.reported_gender.value,
      extraction.reported_gender.confidence,
      extraction.reported_gender.evidence_segment_ids,
      extraction.reported_gender.value === "unknown" ? "UNKNOWN" : "PROPOSED",
      false,
    ),
    intakeField(
      "Scene",
      confirmed?.location.label ?? extraction.location_phrase.value,
      extraction.location_phrase.confidence,
      extraction.location_phrase.evidence_segment_ids,
      extraction.location_phrase.value ? "PROPOSED" : "UNKNOWN",
      Boolean(confirmed?.location),
    ),
  ];

  if (extraction.special_operational_needs.length) {
    fields.push({
      label: "Special operational needs",
      value: extraction.special_operational_needs.join(", "),
      confidence: null,
      status: "proposed",
      evidence: "The canonical schema does not provide field-level evidence for this list.",
    });
  }

  return {
    revision: raw.intake_revision,
    provider,
    locality,
    modelLabel,
    transcript:
      "Transcript text is intentionally omitted from this read model; evidence segment identifiers are shown below.",
    languages: extraction.languages.map((language) => {
      const label = LANGUAGE_LABELS[language.code] ?? humanize(language.code);
      return `${label} ${Math.round(language.probability * 100)}%`;
    }),
    confidence: extraction.overall_confidence,
    fields,
    createdAt: confirmed?.confirmed_at ?? raw.updated_at,
  };
}

function planExplanation(value: Record<string, unknown>): string {
  const objective = typeof value.objective === "string" ? `Objective: ${value.objective}.` : "";
  const warning = typeof value.static_distance_warning === "string"
    ? value.static_distance_warning
    : "";
  return [objective, warning].filter(Boolean).join(" ");
}

function candidateExplanation(
  candidate: RawAllocationCandidate,
  explanation: Record<string, unknown>,
): string {
  if (!candidate.feasible) {
    return candidate.exclusion_codes.length
      ? candidate.exclusion_codes.map(humanize).join("; ")
      : "Excluded by the allocation policy.";
  }
  return planExplanation(explanation) || "Passed the simulated feasibility constraints.";
}

function mapAllocationCandidates(snapshot: RawIncidentSnapshot): AllocationCandidate[] {
  const plan = snapshot.allocation_plan;
  if (!plan) return [];
  return plan.candidates.map((candidate) => ({
    id: candidate.id,
    rank: candidate.rank,
    ambulanceCode: candidate.ambulance_code,
    hospitalCode: candidate.hospital_code,
    sceneEtaMinutes: candidate.eta_to_scene_min,
    hospitalEtaMinutes: candidate.eta_scene_to_hospital_min,
    jointCost: candidate.total_response_cost,
    feasible: candidate.feasible,
    capability: candidate.feasible ? "Feasible" : `Excluded (${candidate.exclusion_codes.length})`,
    explanation: candidateExplanation(candidate, plan.explanation),
    selected: candidate.id === plan.selected_candidate_id,
    ambulanceId: candidate.ambulance_id,
    ambulanceVersion: candidate.ambulance_version,
    hospitalId: candidate.hospital_id,
    hospitalVersion: candidate.hospital_version,
  }));
}

function mapLocationCandidates(candidates: RawLocationCandidate[]): LocationCandidate[] {
  return candidates.map((candidate) => ({
    id: candidate.id,
    displayLabel: candidate.display_label,
    latitude: candidate.latitude,
    longitude: candidate.longitude,
    score: candidate.score,
  }));
}

function mapRouteStatus(leg: RouteLeg["leg"], assignmentState: string | null): RouteLeg["status"] {
  const sceneComplete = new Set([
    "AT_SCENE",
    "TRANSPORTING",
    "ARRIVED_HOSPITAL",
    "HANDOFF_COMPLETE",
    "RELEASED",
  ]);
  const hospitalComplete = new Set(["ARRIVED_HOSPITAL", "HANDOFF_COMPLETE", "RELEASED"]);
  if (leg === "TO_SCENE") {
    if (assignmentState && sceneComplete.has(assignmentState)) return "complete";
    return assignmentState === "EN_ROUTE_SCENE" ? "active" : "preview";
  }
  if (assignmentState && hospitalComplete.has(assignmentState)) return "complete";
  return assignmentState === "TRANSPORTING" ? "active" : "preview";
}

function mapRoute(
  route: RawRoute,
  assignmentState: string | null,
  ambulanceLabel: string,
  sceneLabel: string,
  hospitalLabel: string,
): RouteLeg | null {
  const leg = route.leg === "A" || route.leg === "TO_SCENE"
    ? "TO_SCENE"
    : route.leg === "B" || route.leg === "TO_HOSPITAL"
      ? "TO_HOSPITAL"
      : null;
  if (!leg) return null;
  return {
    leg,
    from: leg === "TO_SCENE" ? ambulanceLabel : sceneLabel,
    to: leg === "TO_SCENE" ? sceneLabel : hospitalLabel,
    etaMinutes: Math.round((route.duration_s / 60) * 10) / 10,
    distanceKm: Math.round((route.distance_m / 1_000) * 100) / 100,
    provider: route.provider,
    status: route.stale ? "preview" : mapRouteStatus(leg, assignmentState),
    version: route.version,
  };
}

function payloadValue(value: unknown): string {
  if (value === null) return "none";
  if (Array.isArray(value)) return value.map(payloadValue).join(", ");
  if (typeof value === "object") return "structured value";
  return String(value);
}

function eventDetail(event: RawEvent): string {
  const entries = Object.entries(event.payload).slice(0, 4);
  if (!entries.length) return `Event sequence ${event.incident_sequence} recorded.`;
  return entries.map(([key, value]) => `${humanize(key)}: ${payloadValue(value)}`).join("; ");
}

function eventTone(eventType: string): TimelineEvent["tone"] {
  if (/(cancel|reject|fail|error|problem|blocked)/i.test(eventType)) return "danger";
  if (/(clarification|expired|stale|manual)/i.test(eventType)) return "warning";
  if (/(accept|acknowledge|arrived|complete|confirm|release)/i.test(eventType)) return "success";
  return "neutral";
}

export function mapTimeline(events: RawEvent[]): TimelineEvent[] {
  return [...events]
    .sort((left, right) => right.incident_sequence - left.incident_sequence)
    .map((event) => ({
      id: event.event_id,
      title: humanize(event.event_type),
      detail: eventDetail(event),
      occurredAt: event.occurred_at,
      actor: event.actor,
      tone: eventTone(event.event_type),
    }));
}

export function mapIncident(
  summary: RawIncidentSummary,
  snapshot: RawIncidentSnapshot,
  events: RawEvent[],
  locationCandidates: RawLocationCandidate[] = [],
): Incident {
  const raw = snapshot.incident;
  const candidates = mapAllocationCandidates(snapshot);
  const rawCandidates = snapshot.allocation_plan?.candidates ?? [];
  const assignedRawCandidate = rawCandidates.find(
    (candidate) =>
      candidate.id === snapshot.allocation_plan?.selected_candidate_id ||
      (snapshot.assignment &&
        candidate.ambulance_id === snapshot.assignment.ambulance_id &&
        candidate.hospital_id === snapshot.assignment.hospital_id),
  );
  const sceneLabel =
    raw.confirmed_intake?.location.label ??
    raw.extraction?.location_phrase.value ??
    "Unresolved fictional location";
  const ambulanceLabel = assignedRawCandidate?.ambulance_code ??
    (snapshot.assignment ? `Resource ${snapshot.assignment.ambulance_id.slice(0, 8)}` : "Unassigned resource");
  const hospitalLabel = assignedRawCandidate?.hospital_code ??
    (snapshot.assignment ? `Destination ${snapshot.assignment.hospital_id.slice(0, 8)}` : "Destination pending");
  const routes = snapshot.routes
    .map((route) =>
      mapRoute(
        route,
        snapshot.assignment?.state ?? null,
        ambulanceLabel,
        sceneLabel,
        hospitalLabel,
      ),
    )
    .filter((route): route is RouteLeg => route !== null);

  const reservationState = mapReservationStatus(snapshot.reservation?.state);
  return {
    id: raw.id || summary.id,
    reference: raw.public_reference || summary.public_reference,
    version: raw.version,
    status: snapshot.assignment
      ? mapCrewStatus(snapshot.assignment.state)
      : mapIncidentStatus(raw.status),
    urgency: mapUrgency(raw.confirmed_intake?.urgency ?? raw.urgency),
    category:
      raw.confirmed_intake?.category ??
      raw.category ??
      raw.extraction?.reported_problem_category.value ??
      "UNKNOWN_OR_AMBIGUOUS",
    locationLabel: sceneLabel,
    locationPrecision: raw.confirmed_intake
      ? `Human-confirmed ${humanize(raw.confirmed_intake.location.source)}`
      : raw.extraction
        ? "Provider-proposed phrase; human confirmation required"
        : "No reviewed coordinate selected",
    locationConfirmed: Boolean(raw.confirmed_intake && raw.scene),
    sourceMode: raw.source_mode.toLowerCase() === "audio" ? "SYNTHETIC_AUDIO" : "TYPED",
    lastUpdatedAt: raw.updated_at,
    assignedAmbulance: snapshot.assignment ? ambulanceLabel : null,
    destination: snapshot.assignment ? hospitalLabel : null,
    reservationStatus: mapReservationStatus(snapshot.reservation?.state),
    currentIntake: mapIntake(snapshot),
    allocationCandidates: candidates,
    routes,
    timeline: mapTimeline(events),
    aggregateStatus: mapIncidentStatus(raw.status),
    proposedCategory: raw.extraction?.reported_problem_category.value,
    proposedUrgency: raw.extraction ? mapUrgency(raw.extraction.operational_urgency.value) : undefined,
    proposedLocationPhrase: raw.extraction?.location_phrase.value,
    locationCandidates: mapLocationCandidates(locationCandidates),
    assignment: snapshot.assignment
      ? {
          id: snapshot.assignment.id,
          version: snapshot.assignment.version,
          state: snapshot.assignment.state,
          ambulanceId: snapshot.assignment.ambulance_id,
          hospitalId: snapshot.assignment.hospital_id,
        }
      : undefined,
    reservation: snapshot.reservation && reservationState
      ? {
          id: snapshot.reservation.id,
          version: snapshot.reservation.version,
          state: reservationState,
          assignmentId: snapshot.reservation.assignment_id,
          hospitalId: snapshot.reservation.hospital_id,
        }
      : undefined,
    allocationPlan: snapshot.allocation_plan
      ? {
          id: snapshot.allocation_plan.id,
          incidentVersion: snapshot.allocation_plan.incident_version,
          solverStatus: snapshot.allocation_plan.solver_status,
        }
      : undefined,
  };
}

export function mapHospitalOffer(raw: RawHospitalOffer): HospitalOffer {
  return {
    id: raw.id,
    incidentReference: raw.incident.public_reference,
    version: raw.version,
    urgency: mapUrgency(raw.incident.urgency),
    category: raw.incident.category ?? "UNKNOWN_OR_AMBIGUOUS",
    hospitalCode: raw.hospital.code,
    capabilityNeeded: raw.resource_code,
    etaMinutes: null,
    expiresAt: raw.expires_at,
    status: mapReservationStatus(raw.state) ?? "RELEASED",
    capacity: {
      available: raw.hospital.simulated_capacity.available_units,
      held: raw.hospital.simulated_capacity.held_units,
      total: raw.hospital.simulated_capacity.total_units,
    },
    readinessItems: (raw.checklist_items ?? []).map((item) => ({
      id: item.id,
      label: humanize(item.item_code),
      acknowledged: item.acknowledged,
      version: item.version,
    })),
    incidentId: raw.incident.id,
    assignmentId: raw.assignment_id,
    assignmentState: raw.assignment_state,
  };
}

function mapCrewStatus(value: string): IncidentStatus {
  switch (value) {
    case "DISPATCHED":
      return "AWAITING_DRIVER_ACK";
    case "EN_ROUTE_SCENE":
      return "EN_ROUTE_TO_SCENE";
    case "AT_SCENE":
    case "TRANSPORTING":
    case "ARRIVED_HOSPITAL":
    case "HANDOFF_COMPLETE":
    case "MANUAL_INTERVENTION":
      return value;
    case "RELEASED":
    case "CANCELLED":
      return "CLOSED";
    default:
      return "MANUAL_INTERVENTION";
  }
}

function connectionFromTelemetry(value: string | null, now: Date): CrewMission["connection"] {
  if (!value) return "offline";
  const ageMs = now.getTime() - new Date(value).getTime();
  if (!Number.isFinite(ageMs) || ageMs > 5 * 60_000) return "offline";
  return ageMs > 2 * 60_000 ? "degraded" : "online";
}

export function mapCrewMission(raw: RawCrewMission | null, now = new Date()): CrewMission | null {
  if (!raw) return null;
  const sceneLabel = raw.incident.scene?.label ?? "Confirmed scene unavailable";
  const hospitalLabel = `${raw.hospital.code} - ${raw.hospital.name}`;
  const routes = raw.routes
    .map((route) =>
      mapRoute(route, raw.assignment.state, raw.ambulance.code, sceneLabel, hospitalLabel),
    )
    .filter((route): route is RouteLeg => route !== null);
  return {
    assignmentId: raw.assignment.id,
    incidentReference: raw.incident.public_reference,
    ambulanceCode: raw.ambulance.code,
    status: mapCrewStatus(raw.assignment.state),
    acknowledged: Boolean(raw.assignment.acknowledged_at),
    sceneLabel,
    destinationLabel: hospitalLabel,
    routeVersion: routes.reduce((latest, route) => Math.max(latest, route.version), 0),
    lastTelemetryAt: raw.ambulance.telemetry_at,
    connection: connectionFromTelemetry(raw.ambulance.telemetry_at, now),
    routes,
    assignmentVersion: raw.assignment.version,
    reservationStatus: mapReservationStatus(raw.reservation_state),
    sceneLatitude: raw.incident.scene?.latitude,
    sceneLongitude: raw.incident.scene?.longitude,
  };
}

const EXPERIMENT_PRESENTATION: Record<string, { purpose: string; metric: string; label: string }> = {
  intake: {
    purpose: "Synthetic intake extraction evaluation",
    metric: "macro_f1",
    label: "Extraction macro-F1 (demonstration)",
  },
  allocation: {
    purpose: "Joint allocation baseline comparison",
    metric: "joint_objective_mean",
    label: "Mean joint objective (demonstration)",
  },
  routing_priority: {
    purpose: "Bounded simulated signal-priority evaluation",
    metric: "simulated_priority_travel_time_delta_s",
    label: "Simulated travel-time delta (seconds)",
  },
  orchestration_faults: {
    purpose: "Durable workflow fault evaluation",
    metric: "recovered_fault_rate",
    label: "Recovered fault rate (demonstration)",
  },
  usability: {
    purpose: "Usability protocol placeholder",
    metric: "sus_mean",
    label: "SUS mean (placeholder)",
  },
};

function mapExperimentStatus(value: string): ExperimentRun["status"] {
  switch (value.toUpperCase()) {
    case "COMPLETED":
      return "complete";
    case "RUNNING":
      return "running";
    case "INVALIDATED":
      return "invalidated";
    default:
      return "queued";
  }
}

export function mapExperimentRun(raw: RawExperimentRun): ExperimentRun {
  const presentation = EXPERIMENT_PRESENTATION[raw.experiment_type];
  const metricValue = presentation && raw.metrics ? raw.metrics[presentation.metric] : undefined;
  const caveat = raw.metrics?.status;
  const result = typeof metricValue === "number"
    ? `${metricValue}${typeof caveat === "string" ? " - demonstration/placeholder only" : ""}`
    : null;
  const status = mapExperimentStatus(raw.status);
  return {
    id: raw.id,
    method: raw.experiment_type.toUpperCase(),
    purpose: presentation?.purpose ?? humanize(raw.experiment_type),
    provider: "none",
    locality: "NOT_APPLICABLE",
    status,
    progress: status === "complete" ? 100 : 0,
    dataset: `${raw.participant_free ? "Participant-free synthetic" : "Restricted study"} - seed ${raw.seed}, n=${raw.repetitions}`,
    startedAt: raw.created_at,
    primaryMetric: presentation?.label ?? "No registered primary metric",
    result,
    participantFree: raw.participant_free,
  };
}

export function mapProviderAvailability(raw: RawProviderStatus): ProviderAvailability[] {
  return raw.providers.map((provider) => {
    const allowed = raw.allowed_providers.includes(provider.provider);
    const safeRouting = raw.automatic_cross_provider_fallback === false;
    return {
      id: provider.provider,
      name: provider.provider === "openai" ? "OpenAI" : "Ollama",
      locality: provider.local ? "LOCAL" : "REMOTE",
      ready: provider.ready && allowed && safeRouting,
      selected: provider.selected,
      model: provider.model,
      policy: provider.provider === "openai"
        ? `${raw.remote_data_policy}; explicit acknowledgement required for every fully synthetic remote invocation`
        : "Local processing with no remote data transfer",
      costLabel: provider.provider === "openai" ? "Metered backend API" : "Local compute",
      latencyLabel: !safeRouting
        ? "Unsupported automatic cross-provider fallback policy"
        : !allowed
        ? "Not allowed by deployment policy"
        : provider.ready
          ? "Backend readiness passed"
          : provider.reason_code
            ? humanize(provider.reason_code)
            : "Unavailable",
    };
  });
}

export function mapServiceHealth(
  readiness: RawReadiness,
  simulation: RawSimulationStatus,
  fetchedAt = new Date().toISOString(),
): ServiceHealth {
  return {
    api: readiness.ready ? "healthy" : "degraded",
    events: readiness.database.ready ? "healthy" : "degraded",
    simulation: simulation.running ? "healthy" : "degraded",
    updatedAt: fetchedAt,
  };
}

export function mapAnalysisResult(raw: RawAnalysisResult, fixture = false): AnalysisResult {
  return {
    incidentId: raw.incident_id,
    incidentVersion: raw.incident_version,
    provider: raw.selected_provider,
    intakeRevision: raw.intake_revision,
    providerStatus: raw.provider_status,
    fallbackUsed: raw.fallback_used,
    fallbackReason: raw.fallback_reason,
    requiresHumanConfirmation: raw.requires_human_confirmation,
    fixture,
  };
}
