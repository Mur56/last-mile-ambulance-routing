export type Role = "dispatcher" | "hospital" | "driver" | "research";

export type ExtractionProvider = "openai" | "ollama";

export type Urgency = "P1" | "P2" | "P3" | "UNKNOWN";

export type IncidentStatus =
  | "DRAFT"
  | "INTAKE_READY"
  | "INTAKE_ANALYZED"
  | "CONFIRMED"
  | "AWAITING_DISPATCH"
  | "DISPATCHED"
  | "EN_ROUTE_SCENE"
  | "CLARIFICATION_REQUIRED"
  | "DISPATCH_APPROVAL_REQUIRED"
  | "AWAITING_DRIVER_ACK"
  | "EN_ROUTE_TO_SCENE"
  | "AT_SCENE"
  | "DESTINATION_REQUIRED"
  | "READY_FOR_TRANSPORT"
  | "TRANSPORTING"
  | "ARRIVED_HOSPITAL"
  | "HANDOFF_COMPLETE"
  | "MANUAL_INTERVENTION"
  | "CANCELLED"
  | "CLOSED";

export type ReservationStatus =
  | "PROPOSED"
  | "HELD"
  | "ACCEPTED"
  | "REJECTED"
  | "EXPIRED"
  | "WITHDRAWN"
  | "RELEASED";

export interface IntakeField {
  label: string;
  value: string;
  confidence: number | null;
  status: "confirmed" | "proposed" | "needs_review";
  evidence: string;
}

export interface IntakeRevision {
  revision: number;
  provider: ExtractionProvider | "manual" | "rule";
  locality: "REMOTE" | "LOCAL" | "MANUAL";
  modelLabel: string;
  transcript: string;
  languages: string[];
  confidence: number | null;
  fields: IntakeField[];
  createdAt: string;
}

export interface AllocationCandidate {
  id: string;
  rank: number | null;
  ambulanceCode: string;
  hospitalCode: string;
  sceneEtaMinutes: number;
  hospitalEtaMinutes: number;
  jointCost: number;
  feasible: boolean;
  capability: string;
  explanation: string;
  selected: boolean;
  ambulanceId?: string;
  ambulanceVersion?: number;
  hospitalId?: string;
  hospitalVersion?: number;
}

export interface LocationCandidate {
  id: string;
  displayLabel: string;
  latitude: number;
  longitude: number;
  score: number;
}

export interface RouteLeg {
  leg: "TO_SCENE" | "TO_HOSPITAL";
  from: string;
  to: string;
  etaMinutes: number;
  distanceKm: number;
  provider: string;
  status: "active" | "preview" | "complete";
  version: number;
}

export interface TimelineEvent {
  id: string;
  title: string;
  detail: string;
  occurredAt: string;
  actor: string;
  tone: "neutral" | "success" | "warning" | "danger";
}

export interface Incident {
  id: string;
  reference: string;
  version: number;
  status: IncidentStatus;
  urgency: Urgency;
  category: string;
  locationLabel: string;
  locationPrecision: string;
  locationConfirmed: boolean;
  sourceMode: "SYNTHETIC_AUDIO" | "TYPED";
  lastUpdatedAt: string;
  assignedAmbulance: string | null;
  destination: string | null;
  reservationStatus: ReservationStatus | null;
  currentIntake: IntakeRevision;
  allocationCandidates: AllocationCandidate[];
  routes: RouteLeg[];
  timeline: TimelineEvent[];
  aggregateStatus?: IncidentStatus;
  proposedCategory?: string;
  proposedUrgency?: Urgency;
  proposedLocationPhrase?: string;
  locationCandidates?: LocationCandidate[];
  assignment?: {
    id: string;
    version: number;
    state: string;
    ambulanceId: string;
    hospitalId: string;
  };
  reservation?: {
    id: string;
    version: number;
    state: ReservationStatus;
    assignmentId: string;
    hospitalId: string;
  };
  allocationPlan?: {
    id: string;
    incidentVersion: number;
    solverStatus: string;
  };
}

export interface HospitalOffer {
  id: string;
  incidentReference: string;
  version: number;
  urgency: Urgency;
  category: string;
  hospitalCode: string;
  capabilityNeeded: string;
  etaMinutes: number | null;
  expiresAt: string;
  status: ReservationStatus;
  capacity: {
    available: number;
    held: number;
    total: number;
  };
  readinessItems: Array<{
    id: string;
    label: string;
    acknowledged: boolean;
    version?: number;
  }>;
  incidentId?: string;
  assignmentId?: string;
  assignmentState?: string;
}

export interface CrewMission {
  assignmentId: string;
  incidentReference: string;
  ambulanceCode: string;
  status: IncidentStatus;
  acknowledged: boolean;
  sceneLabel: string;
  destinationLabel: string | null;
  routeVersion: number;
  lastTelemetryAt: string | null;
  connection: "online" | "degraded" | "offline";
  routes: RouteLeg[];
  assignmentVersion?: number;
  reservationStatus?: ReservationStatus | null;
  sceneLatitude?: number;
  sceneLongitude?: number;
}

export interface ExperimentRun {
  id: string;
  method: string;
  purpose: string;
  provider: ExtractionProvider | "none";
  locality: "REMOTE" | "LOCAL" | "NOT_APPLICABLE";
  status: "queued" | "running" | "complete" | "invalidated";
  progress: number;
  dataset: string;
  startedAt: string | null;
  primaryMetric: string;
  result: string | null;
  participantFree: boolean;
}

export interface ProviderAvailability {
  id: ExtractionProvider;
  name: string;
  locality: "REMOTE" | "LOCAL";
  ready: boolean;
  selected: boolean;
  model: string;
  policy: string;
  costLabel: string;
  latencyLabel: string;
}

export interface ServiceHealth {
  api: "healthy" | "degraded" | "offline";
  events: "healthy" | "degraded" | "offline";
  simulation: "healthy" | "degraded" | "offline";
  updatedAt: string;
}

export interface DashboardData {
  incidents: Incident[];
  hospitalOffers: HospitalOffer[];
  crewMission: CrewMission | null;
  experimentRuns: ExperimentRun[];
  providers: ProviderAvailability[];
  health: ServiceHealth;
}

export interface DashboardLoadResult {
  data: DashboardData;
  source: "api" | "fixture";
  warning: string | null;
}

export interface AnalysisCommand {
  expected_incident_version: number;
  expected_intake_revision: number;
  provider: ExtractionProvider;
  remote_processing_acknowledged: boolean;
}

export interface AnalysisResult {
  incidentId: string;
  incidentVersion: number;
  provider: ExtractionProvider;
  intakeRevision: number;
  providerStatus: string;
  fallbackUsed: boolean;
  fallbackReason: string | null;
  requiresHumanConfirmation: boolean;
  fixture: boolean;
}
