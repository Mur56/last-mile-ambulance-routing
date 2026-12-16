import { useState } from "react";
import type { DashboardCommand } from "../api/commands";
import { ProviderSelector } from "../components/ProviderSelector";
import {
  EmptyState,
  formatClock,
  formatStatus,
  Metric,
  RouteCard,
  SectionHeading,
  StatusPill,
  UrgencyPill,
} from "../components/Ui";
import { providerBadge } from "../lib/providerPolicy";
import type {
  ExtractionProvider,
  HospitalOffer,
  Incident,
  ProviderAvailability,
} from "../types";

interface DispatcherViewProps {
  incidents: Incident[];
  selectedIncidentId: string | null;
  onSelectIncident: (id: string) => void;
  provider: ExtractionProvider;
  providers: ProviderAvailability[];
  onProviderChange: (provider: ExtractionProvider) => void;
  remoteProcessingAcknowledged: boolean;
  onRemoteProcessingAcknowledgementChange: (acknowledged: boolean) => void;
  onAnalyze: (incident: Incident) => void;
  onRefresh: () => void;
  onDemoAction: (message: string) => void;
  analysisBusy: boolean;
  hospitalOffers: HospitalOffer[];
  onCommand: (action: DashboardCommand) => void;
  commandBusy: string | null;
  fixtureMode: boolean;
}

const FORM_STYLE = {
  display: "grid",
  gap: "10px",
  marginTop: "12px",
} as const;

const LABEL_STYLE = {
  display: "grid",
  gap: "5px",
  color: "var(--muted)",
  fontSize: "0.68rem",
  fontWeight: 700,
} as const;

const CONTROL_STYLE = {
  width: "100%",
  minHeight: "38px",
  padding: "8px 10px",
  color: "var(--ink)",
  background: "var(--surface)",
  border: "1px solid var(--line)",
  borderRadius: "9px",
} as const;

const DESTINATION_ASSIGNMENT_STATES = new Set([
  "DISPATCHED",
  "EN_ROUTE_SCENE",
  "AT_SCENE",
  "TRANSPORTING",
  "MANUAL_INTERVENTION",
]);

const RESERVATION_RELEASE_STATES = new Set(["PROPOSED", "HELD", "ACCEPTED"]);

function confidence(value: number | null): string {
  return value === null ? "Not calibrated" : `${Math.round(value * 100)}%`;
}

function operationalStatus(incident: Incident): Incident["status"] {
  return incident.aggregateStatus ?? incident.status;
}

function commandLabel(commandBusy: string | null, type: DashboardCommand["type"], idle: string) {
  return commandBusy === type ? "Submitting..." : idle;
}

export function DispatcherView({
  incidents,
  selectedIncidentId,
  onSelectIncident,
  provider,
  providers,
  onProviderChange,
  remoteProcessingAcknowledged,
  onRemoteProcessingAcknowledgementChange,
  onAnalyze,
  onRefresh,
  onDemoAction,
  analysisBusy,
  hospitalOffers,
  onCommand,
  commandBusy,
  fixtureMode,
}: DispatcherViewProps) {
  const [newScenarioId, setNewScenarioId] = useState("demo-web-intake");
  const [newTimezone, setNewTimezone] = useState("Asia/Kolkata");
  const [newText, setNewText] = useState("");
  const [clarifications, setClarifications] = useState<Record<string, string>>({});
  const [textRevisions, setTextRevisions] = useState<Record<string, string>>({});
  const [locationSelections, setLocationSelections] = useState<Record<string, string>>({});
  const [destinationSelections, setDestinationSelections] = useState<Record<string, string>>({});
  const [resumeSelections, setResumeSelections] = useState<
    Record<string, "DISPATCHED" | "AT_SCENE" | "TRANSPORTING" | "AWAITING_DISPATCH">
  >({});

  const incident = incidents.find((item) => item.id === selectedIncidentId) ?? incidents[0];
  const status = incident ? operationalStatus(incident) : undefined;
  const commandLocked = fixtureMode || commandBusy !== null || analysisBusy;
  const fixtureTitle = fixtureMode
    ? "Fixture mode is read-only. Connect the API to issue this command."
    : undefined;
  const selectedCandidate = incident?.allocationCandidates.find((candidate) => candidate.selected);
  const clarification = incident ? clarifications[incident.id] ?? "" : "";
  const textRevision = incident ? textRevisions[incident.id] ?? "" : "";
  const selectedLocationId = incident ? locationSelections[incident.id] ?? "" : "";
  const selectedLocationIsCurrent = Boolean(
    incident?.locationCandidates?.some((candidate) => candidate.id === selectedLocationId),
  );
  const replacementCandidates = incident
    ? Array.from(
        new Map(
          incident.allocationCandidates
            .filter(
              (candidate) =>
                candidate.feasible &&
                candidate.hospitalId &&
                candidate.hospitalVersion !== undefined &&
                candidate.hospitalId !== incident.assignment?.hospitalId,
            )
            .map((candidate) => [candidate.hospitalId, candidate]),
        ).values(),
      )
    : [];
  const selectedDestinationCandidateId = incident
    ? destinationSelections[incident.id] ?? ""
    : "";
  const selectedDestinationCandidate = replacementCandidates.find(
    (candidate) => candidate.id === selectedDestinationCandidateId,
  );
  const acceptedReplacements = incident?.assignment
    ? hospitalOffers.filter(
        (offer) =>
          offer.incidentId === incident.id &&
          offer.assignmentId === incident.assignment?.id &&
          offer.status === "ACCEPTED" &&
          offer.id !== incident.reservation?.id,
      )
    : [];
  const resumeStatus = incident
    ? resumeSelections[incident.id] ??
      (incident.assignment?.state === "AT_SCENE" ||
      incident.assignment?.state === "TRANSPORTING" ||
      incident.assignment?.state === "DISPATCHED"
        ? incident.assignment.state
        : "AWAITING_DISPATCH")
    : "AWAITING_DISPATCH";
  const createReady =
    /^(demo|sim)-/.test(newScenarioId.trim()) &&
    newScenarioId.trim().length <= 120 &&
    newTimezone.trim().length > 0 &&
    newText.trim().length >= 5 &&
    newText.trim().length <= 4_000;

  return (
    <div className="dispatcher-layout">
      <aside className="incident-queue card" aria-label="Active incident queue">
        <div className="queue-heading">
          <div>
            <span className="eyebrow">Dispatcher queue</span>
            <h2>{incidents.length} active simulations</h2>
          </div>
          <button
            type="button"
            className="icon-button"
            aria-label="Refresh incident queue"
            onClick={onRefresh}
          >
            &#8635;
          </button>
        </div>

        <div className="queue-list">
          {incidents.map((item) => (
            <button
              type="button"
              key={item.id}
              className={`queue-item${item.id === incident?.id ? " queue-item--selected" : ""}`}
              onClick={() => onSelectIncident(item.id)}
              aria-current={item.id === incident?.id ? "true" : undefined}
            >
              <span className="queue-item__topline">
                <UrgencyPill urgency={item.urgency} />
                <strong>{item.reference}</strong>
                <time dateTime={item.lastUpdatedAt}>{formatClock(item.lastUpdatedAt)}</time>
              </span>
              <span className="queue-item__category">{formatStatus(item.category)}</span>
              <span className="queue-item__location">{item.locationLabel}</span>
              <span className="queue-item__state">{formatStatus(operationalStatus(item))}</span>
            </button>
          ))}
        </div>

        <details className="queue-create" open={!incidents.length}>
          <summary className="button button--primary">+ New typed incident</summary>
          <form
            style={FORM_STYLE}
            onSubmit={(event) => {
              event.preventDefault();
              if (!createReady || commandLocked) return;
              onCommand({
                type: "create_typed_incident",
                command: {
                  scenario_id: newScenarioId.trim(),
                  client_timezone: newTimezone.trim(),
                  text: newText.trim(),
                },
              });
            }}
          >
            <label style={LABEL_STYLE}>
              Fictional scenario ID
              <input
                style={CONTROL_STYLE}
                value={newScenarioId}
                maxLength={120}
                onChange={(event) => setNewScenarioId(event.target.value)}
                placeholder="demo-scenario-name"
                required
              />
            </label>
            <label style={LABEL_STYLE}>
              Client timezone
              <input
                style={CONTROL_STYLE}
                value={newTimezone}
                maxLength={64}
                onChange={(event) => setNewTimezone(event.target.value)}
                required
              />
            </label>
            <label style={LABEL_STYLE}>
              Fully synthetic typed intake
              <textarea
                style={CONTROL_STYLE}
                value={newText}
                minLength={5}
                maxLength={4_000}
                rows={5}
                onChange={(event) => setNewText(event.target.value)}
                placeholder="Describe a fictional simulation incident."
                required
              />
            </label>
            <p className="microcopy">
              IDs must start with demo- or sim-. This creates the incident and its first immutable
              intake revision; it does not dispatch a real resource.
            </p>
            <button
              type="submit"
              className="button button--primary button--wide"
              disabled={!createReady || commandLocked}
              title={fixtureTitle}
            >
              {commandLabel(commandBusy, "create_typed_incident", "Create simulation intake")}
            </button>
          </form>
        </details>
      </aside>

      {incident ? (
        <section className="incident-detail" aria-labelledby="incident-detail-heading">
          <div className="incident-hero card">
            <div className="incident-hero__main">
              <span className="eyebrow">Active simulated incident</span>
              <div className="incident-title-line">
                <h1 id="incident-detail-heading">{incident.reference}</h1>
                <UrgencyPill urgency={incident.urgency} />
              </div>
              <p>{formatStatus(incident.category)}</p>
              <div className="inline-pills">
                <StatusPill tone={incident.locationConfirmed ? "success" : "warning"}>
                  {incident.locationConfirmed ? "Scene confirmed" : "Scene unresolved"}
                </StatusPill>
                <StatusPill>{formatStatus(status ?? incident.status)}</StatusPill>
                <StatusPill tone={incident.sourceMode === "SYNTHETIC_AUDIO" ? "local" : "neutral"}>
                  {incident.sourceMode === "SYNTHETIC_AUDIO"
                    ? "Approved synthetic audio"
                    : "Synthetic typed text"}
                </StatusPill>
                {fixtureMode ? <StatusPill tone="warning">Read-only fixture</StatusPill> : null}
              </div>
            </div>

            <div className="incident-hero__location">
              <span className="map-pin" aria-hidden="true">&#9678;</span>
              <div>
                <small>Confirmed simulation scene</small>
                <strong>{incident.locationLabel}</strong>
                <span>{incident.locationPrecision}</span>
              </div>
            </div>
          </div>

          <div className="metric-grid metric-grid--four">
            <Metric
              label="Ambulance"
              value={incident.assignedAmbulance ?? "Not assigned"}
              detail="Fictional resource"
            />
            <Metric
              label="Destination"
              value={incident.destination ?? "Pending"}
              detail="Fictional hospital"
            />
            <Metric
              label="Reservation"
              value={incident.reservationStatus ? formatStatus(incident.reservationStatus) : "None"}
            />
            <Metric
              label="Aggregate version"
              value={`v${incident.version}`}
              detail="Stale actions are rejected"
            />
          </div>

          <div className="content-grid content-grid--intake">
            <article className="card intake-card">
              <SectionHeading
                eyebrow="Agent 1 - intake and uncertainty"
                title="Evidence-linked intake"
                aside={
                  <StatusPill tone={incident.currentIntake.locality === "REMOTE" ? "remote" : "local"}>
                    {incident.currentIntake.locality} - {formatStatus(incident.currentIntake.provider)}
                  </StatusPill>
                }
              />

              <div className="transcript-block">
                <span>
                  Revision {incident.currentIntake.revision} - {incident.currentIntake.modelLabel}
                </span>
                <blockquote>{incident.currentIntake.transcript}</blockquote>
                <div className="language-list" aria-label="Detected languages">
                  {incident.currentIntake.languages.map((language) => (
                    <span key={language}>{language}</span>
                  ))}
                </div>
              </div>

              <div className="intake-fields">
                {incident.currentIntake.fields.map((field) => (
                  <div className="intake-field" key={field.label}>
                    <div>
                      <span>{field.label}</span>
                      <strong>{field.value}</strong>
                    </div>
                    <div className="intake-field__evidence">
                      <span className={`field-state field-state--${field.status}`}>
                        {formatStatus(field.status)}
                      </span>
                      <span>{confidence(field.confidence)}</span>
                      <small>{field.evidence}</small>
                    </div>
                  </div>
                ))}
              </div>

              <div className="action-row">
                <button
                  type="button"
                  className="button button--secondary"
                  onClick={() => onDemoAction(`Correction form opened for ${incident.reference}.`)}
                >
                  Review field corrections
                </button>
              </div>

              {(status === "DRAFT" || status === "CLARIFICATION_REQUIRED") ? (
                <form
                  style={FORM_STYLE}
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (textRevision.trim().length < 5 || commandLocked) return;
                    onCommand({
                      type: "add_incident_text",
                      command: {
                        incident_id: incident.id,
                        expected_incident_version: incident.version,
                        text: textRevision.trim(),
                      },
                    });
                  }}
                >
                  <label style={LABEL_STYLE}>
                    Final synthetic text revision
                    <textarea
                      style={CONTROL_STYLE}
                      value={textRevision}
                      minLength={5}
                      maxLength={4_000}
                      rows={4}
                      onChange={(event) =>
                        setTextRevisions((current) => ({
                          ...current,
                          [incident.id]: event.target.value,
                        }))
                      }
                      required
                    />
                  </label>
                  <button
                    type="submit"
                    className="button button--primary"
                    disabled={textRevision.trim().length < 5 || commandLocked}
                    title={fixtureTitle}
                  >
                    {commandLabel(commandBusy, "add_incident_text", "Submit new intake revision")}
                  </button>
                </form>
              ) : null}

              <form
                style={FORM_STYLE}
                onSubmit={(event) => {
                  event.preventDefault();
                  if (clarification.trim().length < 3 || commandLocked) return;
                  onCommand({
                    type: "request_clarification",
                    command: {
                      incident_id: incident.id,
                      expected_incident_version: incident.version,
                      question: clarification.trim(),
                    },
                  });
                }}
              >
                <label style={LABEL_STYLE}>
                  Dispatcher clarification question
                  <input
                    style={CONTROL_STYLE}
                    value={clarification}
                    minLength={3}
                    maxLength={300}
                    onChange={(event) =>
                      setClarifications((current) => ({
                        ...current,
                        [incident.id]: event.target.value,
                      }))
                    }
                    placeholder="What fictional detail must the caller confirm?"
                  />
                </label>
                <button
                  type="submit"
                  className="button button--quiet"
                  disabled={
                    commandLocked ||
                    clarification.trim().length < 3 ||
                    (status !== "INTAKE_READY" && status !== "INTAKE_ANALYZED")
                  }
                  title={fixtureTitle}
                >
                  {commandLabel(commandBusy, "request_clarification", "Request clarification")}
                </button>
              </form>

              {status === "INTAKE_ANALYZED" ? (
                <form
                  style={FORM_STYLE}
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (
                      !incident.proposedCategory ||
                      !incident.proposedUrgency ||
                      !selectedLocationIsCurrent ||
                      commandLocked
                    ) {
                      return;
                    }
                    onCommand({
                      type: "confirm_intake",
                      command: {
                        incident_id: incident.id,
                        expected_incident_version: incident.version,
                        category: incident.proposedCategory,
                        urgency: incident.proposedUrgency,
                        location_candidate_id: selectedLocationId,
                        reason_code: "DISPATCHER_EVIDENCE_CONFIRMED",
                      },
                    });
                  }}
                >
                  <label style={LABEL_STYLE}>
                    Human-selected fictional location candidate
                    <select
                      style={CONTROL_STYLE}
                      value={selectedLocationIsCurrent ? selectedLocationId : ""}
                      onChange={(event) =>
                        setLocationSelections((current) => ({
                          ...current,
                          [incident.id]: event.target.value,
                        }))
                      }
                    >
                      <option value="">Select a reviewed location...</option>
                      {(incident.locationCandidates ?? []).map((candidate) => (
                        <option value={candidate.id} key={candidate.id}>
                          {candidate.displayLabel} ({Math.round(candidate.score * 100)}% phrase match)
                        </option>
                      ))}
                    </select>
                  </label>
                  <p className="microcopy">
                    Proposed canonical fields: {formatStatus(incident.proposedCategory ?? "missing")} /{" "}
                    {formatStatus(incident.proposedUrgency ?? "missing")}. Selection and confirmation
                    remain human actions.
                  </p>
                  <button
                    type="submit"
                    className="button button--primary"
                    disabled={
                      commandLocked ||
                      !incident.proposedCategory ||
                      !incident.proposedUrgency ||
                      !selectedLocationIsCurrent
                    }
                    title={fixtureTitle}
                  >
                    {commandLabel(commandBusy, "confirm_intake", "Confirm reviewed intake")}
                  </button>
                </form>
              ) : null}
            </article>

            <article className="card provider-card">
              <SectionHeading
                eyebrow="Immutable provider provenance"
                title="Analyze the current intake revision"
              />
              <ProviderSelector
                value={provider}
                onChange={onProviderChange}
                providers={providers}
                remoteProcessingAcknowledged={remoteProcessingAcknowledged}
                onRemoteProcessingAcknowledgementChange={
                  onRemoteProcessingAcknowledgementChange
                }
                disabled={analysisBusy || commandBusy !== null || fixtureMode}
              />
              <button
                type="button"
                className={`button button--wide ${provider === "openai" ? "button--remote" : "button--primary"}`}
                onClick={() => onAnalyze(incident)}
                disabled={
                  fixtureMode ||
                  commandBusy !== null ||
                  analysisBusy ||
                  !providers.find((item) => item.id === provider)?.ready ||
                  incident.currentIntake.revision < 1 ||
                  status !== "INTAKE_READY" ||
                  (provider === "openai" && !remoteProcessingAcknowledged)
                }
                title={fixtureTitle}
              >
                {analysisBusy
                  ? "Analyzing..."
                  : `Analyze revision ${incident.currentIntake.revision} with ${providerBadge(provider)}`}
              </button>
              <p className="microcopy">
                The backend runs only the selected adapter. The extraction remains unconfirmed until a
                dispatcher reviews it. Fixture data is read-only.
              </p>
            </article>
          </div>

          <article className="card allocation-card">
            <SectionHeading
              eyebrow="Agent 2 - joint resource allocation"
              title="Feasible ambulance-hospital pairs"
              aside={
                selectedCandidate ? (
                  <StatusPill tone="success">
                    Candidate {selectedCandidate.rank ?? "unranked"} selected
                  </StatusPill>
                ) : null
              }
            />
            <div className="action-row" style={{ marginBottom: "14px" }}>
              <button
                type="button"
                className="button button--primary"
                disabled={
                  commandLocked || (status !== "CONFIRMED" && status !== "AWAITING_DISPATCH")
                }
                title={fixtureTitle}
                onClick={() =>
                  onCommand({
                    type: "create_allocation_plan",
                    command: {
                      incident_id: incident.id,
                      expected_incident_version: incident.version,
                    },
                  })
                }
              >
                {commandLabel(commandBusy, "create_allocation_plan", "Generate versioned plan")}
              </button>
              <span className="microcopy">
                Requires human-confirmed category, urgency, and scene. No pair is auto-dispatched.
              </span>
            </div>
            {incident.allocationCandidates.length ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Rank</th>
                      <th scope="col">Ambulance</th>
                      <th scope="col">Hospital</th>
                      <th scope="col">Scene ETA</th>
                      <th scope="col">Hospital ETA</th>
                      <th scope="col">Fit</th>
                      <th scope="col">Joint cost</th>
                      <th scope="col"><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {incident.allocationCandidates.map((candidate) => {
                      const resourceVersionsPresent =
                        Boolean(candidate.ambulanceId) &&
                        candidate.ambulanceVersion !== undefined &&
                        Boolean(candidate.hospitalId) &&
                        candidate.hospitalVersion !== undefined;
                      const dispatchReady =
                        status === "AWAITING_DISPATCH" &&
                        !incident.assignment &&
                        candidate.feasible &&
                        !candidate.selected &&
                        resourceVersionsPresent &&
                        Boolean(incident.allocationPlan) &&
                        incident.allocationPlan?.incidentVersion === incident.version;
                      const manualReady =
                        status === "AWAITING_DISPATCH" &&
                        !incident.assignment &&
                        candidate.feasible &&
                        !candidate.selected &&
                        resourceVersionsPresent;
                      return (
                        <tr
                          key={candidate.id}
                          className={candidate.selected ? "table-row--selected" : undefined}
                        >
                          <td>{candidate.rank === null ? "-" : `#${candidate.rank}`}</td>
                          <td><strong>{candidate.ambulanceCode}</strong></td>
                          <td><strong>{candidate.hospitalCode}</strong></td>
                          <td>{candidate.sceneEtaMinutes} min</td>
                          <td>{candidate.hospitalEtaMinutes} min</td>
                          <td><span title={candidate.explanation}>{candidate.capability}</span></td>
                          <td><span className="score">{candidate.jointCost.toFixed(1)}</span></td>
                          <td>
                            <div className="action-row">
                              <button
                                type="button"
                                className="button button--table"
                                disabled={commandLocked || !dispatchReady}
                                title={fixtureTitle}
                                onClick={() => {
                                  if (
                                    !incident.allocationPlan ||
                                    !candidate.ambulanceId ||
                                    candidate.ambulanceVersion === undefined ||
                                    !candidate.hospitalId ||
                                    candidate.hospitalVersion === undefined
                                  ) return;
                                  onCommand({
                                    type: "decide_dispatch",
                                    command: {
                                      incident_id: incident.id,
                                      allocation_plan_id: incident.allocationPlan.id,
                                      candidate_id: candidate.id,
                                      plan_version: incident.allocationPlan.incidentVersion,
                                      ambulance_version: candidate.ambulanceVersion,
                                      hospital_snapshot_version: candidate.hospitalVersion,
                                      decision: "approve",
                                      reason_code: "DISPATCHER_FEASIBLE_PAIR_APPROVED",
                                    },
                                  });
                                }}
                              >
                                {candidate.selected
                                  ? "Selected"
                                  : commandLabel(commandBusy, "decide_dispatch", "Approve dispatch")}
                              </button>
                              <button
                                type="button"
                                className="button button--secondary"
                                disabled={commandLocked || !manualReady}
                                title={fixtureTitle}
                                onClick={() => {
                                  if (
                                    !candidate.ambulanceId ||
                                    candidate.ambulanceVersion === undefined ||
                                    !candidate.hospitalId ||
                                    candidate.hospitalVersion === undefined
                                  ) return;
                                  onCommand({
                                    type: "create_manual_assignment",
                                    command: {
                                      incident_id: incident.id,
                                      expected_incident_version: incident.version,
                                      ambulance_id: candidate.ambulanceId,
                                      ambulance_version: candidate.ambulanceVersion,
                                      hospital_id: candidate.hospitalId,
                                      hospital_version: candidate.hospitalVersion,
                                      reason_code: "DISPATCHER_POLICY_CHECKED_MANUAL_PAIR",
                                    },
                                  });
                                }}
                              >
                                {commandLabel(commandBusy, "create_manual_assignment", "Manual pair")}
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState title="Allocation is safely blocked">
                Confirm the scene, category, and fictional urgency before generating a plan.
              </EmptyState>
            )}
          </article>

          <article className="card allocation-card">
            <SectionHeading
              eyebrow="Human operational gates"
              title="Destination, intervention, and release controls"
              aside={<StatusPill>Version checked - simulation only</StatusPill>}
            />

            {incident.assignment && DESTINATION_ASSIGNMENT_STATES.has(incident.assignment.state) ? (
              <form
                style={FORM_STYLE}
                onSubmit={(event) => {
                  event.preventDefault();
                  if (
                    !selectedDestinationCandidate?.hospitalId ||
                    selectedDestinationCandidate.hospitalVersion === undefined ||
                    !incident.assignment ||
                    commandLocked
                  ) return;
                  onCommand({
                    type: "create_destination_offer",
                    command: {
                      incident_id: incident.id,
                      expected_incident_version: incident.version,
                      assignment_id: incident.assignment.id,
                      assignment_version: incident.assignment.version,
                      hospital_id: selectedDestinationCandidate.hospitalId,
                      hospital_version: selectedDestinationCandidate.hospitalVersion,
                      reason_code: "DISPATCHER_REPLACEMENT_DESTINATION_REQUESTED",
                    },
                  });
                }}
              >
                <label style={LABEL_STYLE}>
                  Policy-feasible replacement destination
                  <select
                    style={CONTROL_STYLE}
                    value={selectedDestinationCandidateId}
                    onChange={(event) =>
                      setDestinationSelections((current) => ({
                        ...current,
                        [incident.id]: event.target.value,
                      }))
                    }
                  >
                    <option value="">Select an alternative hospital...</option>
                    {replacementCandidates.map((candidate) => (
                      <option value={candidate.id} key={candidate.id}>
                        {candidate.hospitalCode} - {candidate.hospitalEtaMinutes} min simulated ETA
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  type="submit"
                  className="button button--secondary"
                  disabled={
                    commandLocked ||
                    !selectedDestinationCandidate?.hospitalId ||
                    selectedDestinationCandidate.hospitalVersion === undefined
                  }
                  title={fixtureTitle}
                >
                  {commandLabel(commandBusy, "create_destination_offer", "Request hospital offer")}
                </button>
                <p className="microcopy">
                  The hospital must independently hold and accept the offer before dispatcher approval.
                </p>
              </form>
            ) : null}

            {acceptedReplacements.length ? (
              <div style={FORM_STYLE}>
                <span className="eyebrow">Hospital-accepted replacement offers</span>
                {acceptedReplacements.map((offer) => (
                  <div className="action-row" key={offer.id}>
                    <strong>{offer.hospitalCode}</strong>
                    <StatusPill tone="success">Accepted v{offer.version}</StatusPill>
                    <button
                      type="button"
                      className="button button--primary"
                      disabled={commandLocked || !incident.assignment}
                      title={fixtureTitle}
                      onClick={() => {
                        if (!incident.assignment) return;
                        onCommand({
                          type: "decide_destination",
                          command: {
                            incident_id: incident.id,
                            expected_incident_version: incident.version,
                            assignment_id: incident.assignment.id,
                            assignment_version: incident.assignment.version,
                            replacement_reservation_id: offer.id,
                            reservation_version: offer.version,
                            decision: "approve",
                            reason_code: "DISPATCHER_ACCEPTED_REPLACEMENT_APPROVED",
                          },
                        });
                      }}
                    >
                      {commandLabel(commandBusy, "decide_destination", "Approve replacement")}
                    </button>
                  </div>
                ))}
              </div>
            ) : null}

            {status === "MANUAL_INTERVENTION" ? (
              <form
                style={FORM_STYLE}
                onSubmit={(event) => {
                  event.preventDefault();
                  if (commandLocked) return;
                  onCommand({
                    type: "resolve_manual_intervention",
                    command: {
                      incident_id: incident.id,
                      expected_incident_version: incident.version,
                      resume_status: resumeStatus,
                      reason_code: "DISPATCHER_MANUAL_INTERVENTION_RESOLVED",
                    },
                  });
                }}
              >
                <label style={LABEL_STYLE}>
                  Reviewed resume state
                  <select
                    style={CONTROL_STYLE}
                    value={resumeStatus}
                    onChange={(event) =>
                      setResumeSelections((current) => ({
                        ...current,
                        [incident.id]: event.target.value as typeof resumeStatus,
                      }))
                    }
                  >
                    <option value="AWAITING_DISPATCH">Awaiting dispatch</option>
                    <option value="DISPATCHED">Dispatched</option>
                    <option value="AT_SCENE">At scene</option>
                    <option value="TRANSPORTING">Transporting</option>
                  </select>
                </label>
                <button
                  type="submit"
                  className="button button--primary"
                  disabled={commandLocked}
                  title={fixtureTitle}
                >
                  {commandLabel(
                    commandBusy,
                    "resolve_manual_intervention",
                    "Resolve manual intervention",
                  )}
                </button>
              </form>
            ) : null}

            <div className="action-row" style={{ marginTop: "16px" }}>
              <button
                type="button"
                className="button button--danger-quiet"
                disabled={
                  commandLocked ||
                  !incident.reservation ||
                  !RESERVATION_RELEASE_STATES.has(incident.reservation.state)
                }
                title={fixtureTitle}
                onClick={() => {
                  if (!incident.reservation) return;
                  onCommand({
                    type: "release_reservation",
                    command: {
                      resource_id: incident.reservation.id,
                      expected_version: incident.reservation.version,
                      reason_code: "DISPATCHER_RESERVATION_RELEASED",
                    },
                  });
                }}
              >
                {commandLabel(commandBusy, "release_reservation", "Release reservation only")}
              </button>
              <button
                type="button"
                className="button button--danger-quiet"
                disabled={
                  commandLocked ||
                  !incident.assignment ||
                  ["CANCELLED", "HANDOFF_COMPLETE", "RELEASED"].includes(
                    incident.assignment.state,
                  )
                }
                title={fixtureTitle}
                onClick={() => {
                  if (!incident.assignment) return;
                  onCommand({
                    type: "release_assignment",
                    command: {
                      resource_id: incident.assignment.id,
                      expected_version: incident.assignment.version,
                      reason_code: "DISPATCHER_ASSIGNMENT_RELEASED_TO_MANUAL_REVIEW",
                    },
                  });
                }}
              >
                {commandLabel(commandBusy, "release_assignment", "Release assignment")}
              </button>
              <span className="microcopy">
                Release actions affect only fictional resources and require current aggregate versions.
              </span>
            </div>
          </article>

          <div className="content-grid content-grid--routes">
            <section className="card">
              <SectionHeading eyebrow="Agent 4 - two-leg mobility" title="Route state" />
              <div className="route-stack">
                {incident.routes.length ? (
                  incident.routes.map((route) => (
                    <RouteCard key={`${route.leg}-${route.version}`} route={route} />
                  ))
                ) : (
                  <EmptyState title="No route issued">
                    A safe allocation and human approval are required first.
                  </EmptyState>
                )}
              </div>
            </section>

            <section className="card">
              <SectionHeading eyebrow="Recorded domain events" title="Decision timeline" />
              <ol className="timeline">
                {incident.timeline.map((event) => (
                  <li key={event.id} className={`timeline__item timeline__item--${event.tone}`}>
                    <span className="timeline__dot" aria-hidden="true" />
                    <div>
                      <div className="timeline__title">
                        <strong>{event.title}</strong>
                        <time dateTime={event.occurredAt}>{formatClock(event.occurredAt)}</time>
                      </div>
                      <p>{event.detail}</p>
                      <small>{event.actor}</small>
                    </div>
                  </li>
                ))}
              </ol>
            </section>
          </div>
        </section>
      ) : (
        <section className="incident-detail">
          <EmptyState title="No active simulated incidents">
            Use the typed incident form to create a fictional intake after connecting the API.
          </EmptyState>
        </section>
      )}
    </div>
  );
}
