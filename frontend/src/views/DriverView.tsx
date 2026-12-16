import { useEffect, useState, type FormEvent } from "react";
import type { DashboardCommand } from "../api/commands";
import { EmptyState, formatStatus, Metric, RouteCard, SectionHeading, StatusPill } from "../components/Ui";
import type { CrewMission } from "../types";

interface DriverViewProps {
  mission: CrewMission | null;
  onDemoAction: (message: string) => void;
  onCommand: (action: DashboardCommand) => void;
  commandBusy: string | null;
  fixtureMode: boolean;
}

type PhaseAction = {
  action: "acknowledge" | "arrived-scene" | "pickup-complete" | "arrived-hospital";
  label: string;
  reasonCode: string;
  preconditionMet: boolean;
  blockedReason?: string;
};

function currentPhaseAction(mission: CrewMission): PhaseAction | null {
  switch (mission.status) {
    case "AWAITING_DRIVER_ACK":
    case "DISPATCHED":
      return {
        action: "acknowledge",
        label: "Acknowledge simulated mission",
        reasonCode: "CREW_ACKNOWLEDGED_SIMULATED_DISPATCH",
        preconditionMet: true,
      };
    case "EN_ROUTE_SCENE":
    case "EN_ROUTE_TO_SCENE":
      return {
        action: "arrived-scene",
        label: "Confirm arrived at scene",
        reasonCode: "CREW_CONFIRMED_SIMULATED_SCENE_ARRIVAL",
        preconditionMet: true,
      };
    case "AT_SCENE":
      return {
        action: "pickup-complete",
        label: "Confirm pickup complete",
        reasonCode: "CREW_CONFIRMED_SIMULATED_PICKUP",
        preconditionMet: mission.reservationStatus === "ACCEPTED",
        blockedReason: "Pickup confirmation requires an accepted simulated destination.",
      };
    case "TRANSPORTING":
      return {
        action: "arrived-hospital",
        label: "Confirm arrived at hospital",
        reasonCode: "CREW_CONFIRMED_SIMULATED_HOSPITAL_ARRIVAL",
        preconditionMet: true,
      };
    default:
      return null;
  }
}

function validVersion(value: number | undefined): value is number {
  return Number.isInteger(value) && (value ?? 0) > 0;
}

export function DriverView({
  mission,
  onDemoAction,
  onCommand,
  commandBusy,
  fixtureMode,
}: DriverViewProps) {
  const [latitude, setLatitude] = useState(mission?.sceneLatitude ?? 19.076);
  const [longitude, setLongitude] = useState(mission?.sceneLongitude ?? 72.8777);
  const [speedKmh, setSpeedKmh] = useState(0);

  useEffect(() => {
    setLatitude(mission?.sceneLatitude ?? 19.076);
    setLongitude(mission?.sceneLongitude ?? 72.8777);
    setSpeedKmh(0);
  }, [mission?.assignmentId, mission?.sceneLatitude, mission?.sceneLongitude]);

  if (!mission) {
    return <EmptyState title="No assigned simulated mission">The current backend identity has no visible active assignment.</EmptyState>;
  }

  const assignmentId = mission.assignmentId;
  const activeRoute = mission.routes.find((route) => route.status === "active");
  const phaseAction = currentPhaseAction(mission);
  const assignmentVersionAvailable = validVersion(mission.assignmentVersion);
  const commandBlocked = fixtureMode || commandBusy !== null;
  const phaseActionDisabled =
    commandBlocked ||
    !assignmentVersionAvailable ||
    phaseAction === null ||
    !phaseAction.preconditionMet;
  const problemAllowed = new Set([
    "AWAITING_DRIVER_ACK",
    "DISPATCHED",
    "EN_ROUTE_SCENE",
    "EN_ROUTE_TO_SCENE",
    "AT_SCENE",
    "TRANSPORTING",
  ]).has(mission.status);
  const telemetryValid =
    Number.isFinite(latitude) &&
    latitude >= 18.85 &&
    latitude <= 19.35 &&
    Number.isFinite(longitude) &&
    longitude >= 72.75 &&
    longitude <= 73.1 &&
    Number.isFinite(speedKmh) &&
    speedKmh >= 0 &&
    speedKmh <= 160;

  function submitTelemetry(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (commandBlocked || !telemetryValid) return;
    onCommand({
      type: "crew_telemetry",
      command: {
        assignment_id: assignmentId,
        latitude,
        longitude,
        speed_kmh: speedKmh,
      },
    });
  }

  return (
    <div className="driver-page">
      <SectionHeading
        eyebrow={`Crew view · ${mission.ambulanceCode}`}
        title={mission.incidentReference}
        aside={
          <StatusPill tone={mission.connection === "online" ? "success" : "warning"}>
            {formatStatus(mission.connection)} · simulated telemetry
          </StatusPill>
        }
      />

      <div className="driver-warning" role="note">
        <strong>Not a navigation or clinical application.</strong>
        <span>Confirm every phase manually. GPS/geofence candidates never advance the mission by themselves.</span>
      </div>

      <div className="driver-grid">
        <section className="card driver-primary">
          <span className="eyebrow">Current phase</span>
          <h2>{formatStatus(mission.status)}</h2>
          <div className="driver-destination">
            <span>Proceed in simulation to</span>
            <strong>{activeRoute?.to ?? mission.sceneLabel}</strong>
            <small>Route v{mission.routeVersion} · {activeRoute ? formatStatus(activeRoute.provider) : "Provider unavailable"}</small>
          </div>

          <div className="metric-grid metric-grid--three">
            <Metric label="ETA" value={activeRoute ? `${activeRoute.etaMinutes} min` : "Unavailable"} />
            <Metric label="Distance" value={activeRoute ? `${activeRoute.distanceKm.toFixed(1)} km` : "—"} />
            <Metric label="Mission ack" value={mission.acknowledged ? "Confirmed" : "Required"} />
          </div>

          <div className="phase-actions">
            <button
              type="button"
              className="button button--primary button--large"
              disabled={phaseActionDisabled}
              onClick={() => {
                if (!phaseAction || !validVersion(mission.assignmentVersion)) return;
                onCommand({
                  type: "crew_action",
                  command: {
                    action: phaseAction.action,
                    resource_id: mission.assignmentId,
                    expected_version: mission.assignmentVersion,
                    reason_code: phaseAction.reasonCode,
                  },
                });
              }}
            >
              {commandBusy === "crew_action" ? "Submitting…" : phaseAction?.label ?? "No phase action available"}
            </button>
            <button
              type="button"
              className="button button--secondary button--large"
              disabled={commandBlocked || !assignmentVersionAvailable || !problemAllowed}
              onClick={() => {
                if (!validVersion(mission.assignmentVersion)) return;
                onCommand({
                  type: "crew_action",
                  command: {
                    action: "report-problem",
                    resource_id: mission.assignmentId,
                    expected_version: mission.assignmentVersion,
                    reason_code: "CREW_REPORTED_ROUTE_OR_VEHICLE_PROBLEM",
                  },
                });
              }}
            >
              Report route or vehicle problem
            </button>
          </div>
          {fixtureMode ? (
            <p className="microcopy">Fixture mode is read-only. Connect the API to confirm a mission phase.</p>
          ) : !assignmentVersionAvailable ? (
            <p className="microcopy">Phase controls are locked because the assignment version is unavailable.</p>
          ) : phaseAction && !phaseAction.preconditionMet ? (
            <p className="microcopy">{phaseAction.blockedReason}</p>
          ) : null}
        </section>

        <aside className="card driver-contact">
          <span className="eyebrow">Mission facts</span>
          <dl>
            <div><dt>Scene</dt><dd>{mission.sceneLabel}</dd></div>
            <div><dt>Destination</dt><dd>{mission.destinationLabel ?? "Awaiting acceptance"}</dd></div>
            <div><dt>Assignment</dt><dd>{mission.assignmentId}</dd></div>
            <div><dt>Latest route</dt><dd>Version {mission.routeVersion}</dd></div>
          </dl>
          <button type="button" className="button button--danger-quiet button--wide" onClick={() => onDemoAction(`Dispatcher assistance requested for ${mission.incidentReference}.`)}>Request dispatcher assistance</button>
        </aside>
      </div>

      <section className="card">
        <SectionHeading eyebrow="Two-leg mission plan" title="Current and preview routes" />
        <div className="route-grid">
          {mission.routes.map((route) => <RouteCard key={`${route.leg}-${route.version}`} route={route} />)}
        </div>
      </section>

      <section className="card">
        <SectionHeading
          eyebrow="Bounded Mumbai simulator input"
          title="Submit fictional vehicle telemetry"
          aside={<StatusPill tone={telemetryValid ? "success" : "warning"}>{telemetryValid ? "Within bounds" : "Check values"}</StatusPill>}
        />
        <form onSubmit={submitTelemetry}>
          <div className="metric-grid metric-grid--three">
            <label className="metric">
              <span>Latitude (18.85–19.35)</span>
              <input
                type="number"
                min="18.85"
                max="19.35"
                step="0.000001"
                value={latitude}
                disabled={commandBlocked}
                onChange={(event) => setLatitude(Number(event.currentTarget.value))}
              />
            </label>
            <label className="metric">
              <span>Longitude (72.75–73.10)</span>
              <input
                type="number"
                min="72.75"
                max="73.1"
                step="0.000001"
                value={longitude}
                disabled={commandBlocked}
                onChange={(event) => setLongitude(Number(event.currentTarget.value))}
              />
            </label>
            <label className="metric">
              <span>Simulated speed (0–160 km/h)</span>
              <input
                type="number"
                min="0"
                max="160"
                step="0.1"
                value={speedKmh}
                disabled={commandBlocked}
                onChange={(event) => setSpeedKmh(Number(event.currentTarget.value))}
              />
            </label>
          </div>
          <div className="action-row">
            <button
              type="submit"
              className="button button--secondary"
              disabled={commandBlocked || !telemetryValid}
            >
              {commandBusy === "crew_telemetry" ? "Submitting…" : "Submit simulated telemetry"}
            </button>
            <span className="microcopy">Simulator input only; it never advances a mission phase.</span>
          </div>
        </form>
      </section>
    </div>
  );
}
