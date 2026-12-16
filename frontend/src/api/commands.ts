import type { Urgency } from "../types";
import { mutationHeaders, requestJson, type ApiIdentity } from "./http";

export interface MutationContext {
  fixtureMode: boolean;
  identity: ApiIdentity;
}

export class FixtureModeMutationError extends Error {
  constructor() {
    super("Fixture mode is read-only; connect the API before issuing a simulation command.");
    this.name = "FixtureModeMutationError";
  }
}

function assertMutable(context: MutationContext): void {
  if (context.fixtureMode) throw new FixtureModeMutationError();
}

async function mutate<T>(
  path: string,
  body: Record<string, unknown>,
  context: MutationContext,
  expectedVersion?: number,
  method: "POST" | "PATCH" = "POST",
): Promise<T> {
  assertMutable(context);
  return requestJson<T>(path, {
    method,
    headers: mutationHeaders(context.identity, expectedVersion),
    body: JSON.stringify(body),
  });
}

export interface CreateTypedIncidentCommand {
  scenario_id: string;
  client_timezone: string;
  text: string;
}

interface CreatedIncident {
  id: string;
  version: number;
}

export async function createTypedIncident(
  command: CreateTypedIncidentCommand,
  context: MutationContext,
): Promise<unknown> {
  const created = await mutate<CreatedIncident>(
    "/incidents",
    {
      source_mode: "text",
      scenario_id: command.scenario_id,
      client_timezone: command.client_timezone,
    },
    context,
  );
  return addIncidentText(
    {
      incident_id: created.id,
      expected_incident_version: created.version,
      text: command.text,
    },
    context,
  );
}

export interface AddIncidentTextCommand {
  incident_id: string;
  expected_incident_version: number;
  text: string;
}

export function addIncidentText(
  command: AddIncidentTextCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/incidents/${encodeURIComponent(command.incident_id)}/text-input`,
    {
      expected_incident_version: command.expected_incident_version,
      text: command.text,
    },
    context,
    command.expected_incident_version,
  );
}

export interface ConfirmIntakeCommand {
  incident_id: string;
  expected_incident_version: number;
  category: string;
  urgency: Urgency;
  location_candidate_id: string;
  reason_code: string;
}

export function confirmIntake(
  command: ConfirmIntakeCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/incidents/${encodeURIComponent(command.incident_id)}/intake/actions/confirm`,
    {
      expected_incident_version: command.expected_incident_version,
      category: command.category,
      urgency: command.urgency,
      location_candidate_id: command.location_candidate_id,
      reason_code: command.reason_code,
    },
    context,
    command.expected_incident_version,
  );
}

export interface ClarificationCommand {
  incident_id: string;
  expected_incident_version: number;
  question: string;
}

export function requestClarification(
  command: ClarificationCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/incidents/${encodeURIComponent(command.incident_id)}/intake/actions/request-clarification`,
    {
      expected_incident_version: command.expected_incident_version,
      question: command.question,
    },
    context,
    command.expected_incident_version,
  );
}

export interface IncidentVersionCommand {
  incident_id: string;
  expected_incident_version: number;
}

export function createAllocationPlan(
  command: IncidentVersionCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/incidents/${encodeURIComponent(command.incident_id)}/allocation-plans`,
    { expected_incident_version: command.expected_incident_version },
    context,
    command.expected_incident_version,
  );
}

export interface DispatchDecisionCommand {
  incident_id: string;
  allocation_plan_id: string;
  candidate_id: string;
  plan_version: number;
  ambulance_version: number;
  hospital_snapshot_version: number;
  decision: "approve" | "reject";
  reason_code: string;
}

export function decideDispatch(
  command: DispatchDecisionCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/incidents/${encodeURIComponent(command.incident_id)}/dispatch-decisions`,
    {
      allocation_plan_id: command.allocation_plan_id,
      candidate_id: command.candidate_id,
      plan_version: command.plan_version,
      ambulance_version: command.ambulance_version,
      hospital_snapshot_version: command.hospital_snapshot_version,
      decision: command.decision,
      reason_code: command.reason_code,
    },
    context,
    command.plan_version,
  );
}

export interface ManualAssignmentCommand {
  incident_id: string;
  expected_incident_version: number;
  ambulance_id: string;
  ambulance_version: number;
  hospital_id: string;
  hospital_version: number;
  reason_code: string;
}

export function createManualAssignment(
  command: ManualAssignmentCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/incidents/${encodeURIComponent(command.incident_id)}/manual-assignments`,
    {
      expected_incident_version: command.expected_incident_version,
      ambulance_id: command.ambulance_id,
      ambulance_version: command.ambulance_version,
      hospital_id: command.hospital_id,
      hospital_version: command.hospital_version,
      reason_code: command.reason_code,
    },
    context,
    command.expected_incident_version,
  );
}

export interface DestinationOfferCommand {
  incident_id: string;
  expected_incident_version: number;
  assignment_id: string;
  assignment_version: number;
  hospital_id: string;
  hospital_version: number;
  reason_code: string;
}

export function createDestinationOffer(
  command: DestinationOfferCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/incidents/${encodeURIComponent(command.incident_id)}/destination-offers`,
    {
      expected_incident_version: command.expected_incident_version,
      assignment_id: command.assignment_id,
      assignment_version: command.assignment_version,
      hospital_id: command.hospital_id,
      hospital_version: command.hospital_version,
      reason_code: command.reason_code,
    },
    context,
    command.expected_incident_version,
  );
}

export interface DestinationDecisionCommand {
  incident_id: string;
  expected_incident_version: number;
  assignment_id: string;
  assignment_version: number;
  replacement_reservation_id: string;
  reservation_version: number;
  decision: "approve" | "decline";
  reason_code: string;
}

export function decideDestination(
  command: DestinationDecisionCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/incidents/${encodeURIComponent(command.incident_id)}/destination-decisions`,
    {
      expected_incident_version: command.expected_incident_version,
      assignment_id: command.assignment_id,
      assignment_version: command.assignment_version,
      replacement_reservation_id: command.replacement_reservation_id,
      reservation_version: command.reservation_version,
      decision: command.decision,
      reason_code: command.reason_code,
    },
    context,
    command.expected_incident_version,
  );
}

export interface ManualResolutionCommand extends IncidentVersionCommand {
  resume_status: "DISPATCHED" | "AT_SCENE" | "TRANSPORTING" | "AWAITING_DISPATCH";
  reason_code: string;
}

export function resolveManualIntervention(
  command: ManualResolutionCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/incidents/${encodeURIComponent(command.incident_id)}/manual-intervention/actions/resolve`,
    {
      expected_incident_version: command.expected_incident_version,
      resume_status: command.resume_status,
      reason_code: command.reason_code,
    },
    context,
    command.expected_incident_version,
  );
}

export interface VersionedResourceCommand {
  resource_id: string;
  expected_version: number;
  reason_code?: string;
}

export function releaseAssignment(
  command: VersionedResourceCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/assignments/${encodeURIComponent(command.resource_id)}/actions/release`,
    { expected_version: command.expected_version, reason_code: command.reason_code },
    context,
    command.expected_version,
  );
}

export function releaseReservation(
  command: VersionedResourceCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/hospital/reservations/${encodeURIComponent(command.resource_id)}/actions/release`,
    { expected_version: command.expected_version, reason_code: command.reason_code },
    context,
    command.expected_version,
  );
}

export interface HospitalOfferActionCommand extends VersionedResourceCommand {
  action: "hold" | "accept" | "reject" | "withdraw";
}

export function actOnHospitalOffer(
  command: HospitalOfferActionCommand,
  context: MutationContext,
): Promise<unknown> {
  const actionPath = command.action === "withdraw"
    ? `/hospital/reservations/${encodeURIComponent(command.resource_id)}/actions/withdraw`
    : `/hospital/offers/${encodeURIComponent(command.resource_id)}/actions/${command.action}`;
  return mutate(
    actionPath,
    { expected_version: command.expected_version, reason_code: command.reason_code },
    context,
    command.expected_version,
  );
}

export function acknowledgePrealert(
  command: VersionedResourceCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/hospital/reservations/${encodeURIComponent(command.resource_id)}/actions/acknowledge-prealert`,
    { expected_version: command.expected_version, reason_code: command.reason_code },
    context,
    command.expected_version,
  );
}

export interface ChecklistCommand extends VersionedResourceCommand {
  acknowledged: boolean;
}

export function updateHospitalChecklist(
  command: ChecklistCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/hospital/checklist-items/${encodeURIComponent(command.resource_id)}`,
    {
      expected_version: command.expected_version,
      acknowledged: command.acknowledged,
      reason_code: command.reason_code ?? "HOSPITAL_READINESS_REVIEWED",
    },
    context,
    command.expected_version,
    "PATCH",
  );
}

export function confirmHospitalHandoff(
  command: VersionedResourceCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/hospital/assignments/${encodeURIComponent(command.resource_id)}/actions/confirm-handoff`,
    { expected_version: command.expected_version, reason_code: command.reason_code },
    context,
    command.expected_version,
  );
}

export interface CrewActionCommand extends VersionedResourceCommand {
  action: "acknowledge" | "arrived-scene" | "pickup-complete" | "arrived-hospital" | "report-problem";
}

export function performCrewAction(
  command: CrewActionCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/assignments/${encodeURIComponent(command.resource_id)}/actions/${command.action}`,
    { expected_version: command.expected_version, reason_code: command.reason_code },
    context,
    command.expected_version,
  );
}

export interface TelemetryCommand {
  assignment_id: string;
  latitude: number;
  longitude: number;
  speed_kmh: number;
}

export function sendCrewTelemetry(
  command: TelemetryCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate(
    `/assignments/${encodeURIComponent(command.assignment_id)}/telemetry`,
    {
      latitude: command.latitude,
      longitude: command.longitude,
      speed_kmh: command.speed_kmh,
    },
    context,
  );
}

export interface ExperimentCommand {
  experiment_type: "intake" | "allocation" | "routing_priority" | "orchestration_faults" | "usability";
  seed: number;
  repetitions: number;
  manifest: Record<string, unknown>;
}

export function createExperiment(
  command: ExperimentCommand,
  context: MutationContext,
): Promise<unknown> {
  return mutate("/research/experiment-runs", { ...command }, context);
}

export type DashboardCommand =
  | { type: "create_typed_incident"; command: CreateTypedIncidentCommand }
  | { type: "add_incident_text"; command: AddIncidentTextCommand }
  | { type: "confirm_intake"; command: ConfirmIntakeCommand }
  | { type: "request_clarification"; command: ClarificationCommand }
  | { type: "create_allocation_plan"; command: IncidentVersionCommand }
  | { type: "decide_dispatch"; command: DispatchDecisionCommand }
  | { type: "create_manual_assignment"; command: ManualAssignmentCommand }
  | { type: "create_destination_offer"; command: DestinationOfferCommand }
  | { type: "decide_destination"; command: DestinationDecisionCommand }
  | { type: "resolve_manual_intervention"; command: ManualResolutionCommand }
  | { type: "release_assignment"; command: VersionedResourceCommand }
  | { type: "release_reservation"; command: VersionedResourceCommand }
  | { type: "hospital_offer_action"; command: HospitalOfferActionCommand }
  | { type: "acknowledge_prealert"; command: VersionedResourceCommand }
  | { type: "update_hospital_checklist"; command: ChecklistCommand }
  | { type: "confirm_hospital_handoff"; command: VersionedResourceCommand }
  | { type: "crew_action"; command: CrewActionCommand }
  | { type: "crew_telemetry"; command: TelemetryCommand }
  | { type: "create_experiment"; command: ExperimentCommand };

export function executeDashboardCommand(
  action: DashboardCommand,
  context: MutationContext,
): Promise<unknown> {
  switch (action.type) {
    case "create_typed_incident":
      return createTypedIncident(action.command, context);
    case "add_incident_text":
      return addIncidentText(action.command, context);
    case "confirm_intake":
      return confirmIntake(action.command, context);
    case "request_clarification":
      return requestClarification(action.command, context);
    case "create_allocation_plan":
      return createAllocationPlan(action.command, context);
    case "decide_dispatch":
      return decideDispatch(action.command, context);
    case "create_manual_assignment":
      return createManualAssignment(action.command, context);
    case "create_destination_offer":
      return createDestinationOffer(action.command, context);
    case "decide_destination":
      return decideDestination(action.command, context);
    case "resolve_manual_intervention":
      return resolveManualIntervention(action.command, context);
    case "release_assignment":
      return releaseAssignment(action.command, context);
    case "release_reservation":
      return releaseReservation(action.command, context);
    case "hospital_offer_action":
      return actOnHospitalOffer(action.command, context);
    case "acknowledge_prealert":
      return acknowledgePrealert(action.command, context);
    case "update_hospital_checklist":
      return updateHospitalChecklist(action.command, context);
    case "confirm_hospital_handoff":
      return confirmHospitalHandoff(action.command, context);
    case "crew_action":
      return performCrewAction(action.command, context);
    case "crew_telemetry":
      return sendCrewTelemetry(action.command, context);
    case "create_experiment":
      return createExperiment(action.command, context);
  }
}
