import { EmptyState, formatStatus, Metric, SectionHeading, StatusPill, UrgencyPill } from "../components/Ui";
import type { DashboardCommand } from "../api/commands";
import type { HospitalOffer, Incident } from "../types";

interface HospitalViewProps {
  offers: HospitalOffer[];
  incidents: Incident[];
  onDemoAction: (message: string) => void;
  onCommand: (action: DashboardCommand) => void;
  commandBusy: string | null;
  fixtureMode: boolean;
}

function remainingLabel(expiresAt: string): string {
  const seconds = Math.max(0, Math.floor((new Date(expiresAt).getTime() - Date.now()) / 1000));
  if (seconds === 0) return "Expired";
  return `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, "0")}s`;
}

function validVersion(value: number | undefined): value is number {
  return Number.isInteger(value) && (value ?? 0) > 0;
}

function handoffAssignment(offer: HospitalOffer, incidents: Incident[]) {
  const incident = incidents.find((item) =>
    offer.incidentId ? item.id === offer.incidentId : item.reference === offer.incidentReference,
  );
  const assignment = incident?.assignment;
  if (
    !assignment ||
    !offer.assignmentId ||
    assignment.id !== offer.assignmentId ||
    assignment.state !== "ARRIVED_HOSPITAL" ||
    !validVersion(assignment.version)
  ) {
    return null;
  }
  return assignment;
}

export function HospitalView({
  offers,
  incidents,
  onCommand,
  commandBusy,
  fixtureMode,
}: HospitalViewProps) {
  const pending = offers.filter((offer) => offer.status === "PROPOSED" || offer.status === "HELD");
  const active = offers.filter((offer) => offer.status === "ACCEPTED");
  const availableUnits = offers[0]?.capacity.available;
  const commandBlocked = fixtureMode || commandBusy !== null;

  return (
    <div className="role-page">
      <SectionHeading
        eyebrow="Hospital coordination · backend-identity scope"
        title="Offers and fictional readiness"
        aside={<StatusPill tone="success">Simulation capacity feed fresh</StatusPill>}
      />

      <div className="metric-grid metric-grid--four">
        <Metric label="Pending offers" value={pending.length} detail="Backend creation-time order" />
        <Metric label="Accepted reservations" value={active.length} />
        <Metric label="Available fictional units" value={availableUnits ?? "No snapshot"} detail="Latest offer snapshot" />
        <Metric label="Unacknowledged items" value={offers.flatMap((offer) => offer.readinessItems).filter((item) => !item.acknowledged).length} />
      </div>

      <section className="offer-grid" aria-label="Hospital offers">
        {offers.map((offer) => {
          const offerVersionAvailable = validVersion(offer.version);
          const expiryTime = new Date(offer.expiresAt).getTime();
          const offerExpired = !Number.isFinite(expiryTime) || expiryTime <= Date.now();
          const assignment = handoffAssignment(offer, incidents);
          const offerActionDisabled = commandBlocked || !offerVersionAvailable;

          return (
          <article className={`card offer-card offer-card--${offer.status.toLowerCase()}`} key={offer.id}>
            <div className="offer-card__heading">
              <div>
                <UrgencyPill urgency={offer.urgency} />
                <span className="eyebrow">{offer.incidentReference}</span>
              </div>
              <StatusPill tone={offer.status === "ACCEPTED" ? "success" : "warning"}>
                {formatStatus(offer.status)}
              </StatusPill>
            </div>

            <h2>{formatStatus(offer.category)}</h2>
            <p className="offer-card__capability">Required fictional capability: <strong>{offer.capabilityNeeded}</strong></p>

            <div className="offer-facts">
              <Metric label="Simulated ETA" value={offer.etaMinutes === null ? "Not provided" : `${offer.etaMinutes} min`} />
              <Metric label="Response window" value={remainingLabel(offer.expiresAt)} detail="Server-controlled in live API" />
              <Metric label="Capacity" value={`${offer.capacity.available} available`} detail={`${offer.capacity.held} held · ${offer.capacity.total} total`} />
            </div>

            <div className="readiness-list">
              <h3>Operational readiness — no treatment orders</h3>
              {offer.readinessItems.length ? (
                offer.readinessItems.map((item) => (
                  <label key={item.id}>
                    <input
                      type="checkbox"
                      checked={item.acknowledged}
                      disabled={
                        commandBlocked ||
                        offer.status !== "ACCEPTED" ||
                        !validVersion(item.version)
                      }
                      onChange={() => {
                        if (!validVersion(item.version)) return;
                        onCommand({
                          type: "update_hospital_checklist",
                          command: {
                            resource_id: item.id,
                            expected_version: item.version,
                            acknowledged: !item.acknowledged,
                            reason_code: item.acknowledged
                              ? "SIMULATED_READINESS_REOPENED"
                              : "SIMULATED_READINESS_CONFIRMED",
                          },
                        });
                      }}
                    />
                    <span>{item.label}</span>
                  </label>
                ))
              ) : (
                <p className="microcopy">No readiness checklist state is included in this API read model.</p>
              )}
            </div>

            <div className="action-row action-row--hospital">
              {offer.status === "PROPOSED" ? (
                <>
                  <button
                    type="button"
                    className="button button--secondary"
                    disabled={offerActionDisabled || offerExpired}
                    onClick={() => onCommand({
                      type: "hospital_offer_action",
                      command: {
                        action: "hold",
                        resource_id: offer.id,
                        expected_version: offer.version,
                        reason_code: "SIMULATED_CAPACITY_HELD",
                      },
                    })}
                  >
                    {commandBusy === "hospital_offer_action" ? "Submitting…" : "Place hold"}
                  </button>
                  <button
                    type="button"
                    className="button button--danger-quiet"
                    disabled={offerActionDisabled}
                    onClick={() => onCommand({
                      type: "hospital_offer_action",
                      command: {
                        action: "reject",
                        resource_id: offer.id,
                        expected_version: offer.version,
                        reason_code: "HOSPITAL_DECLINED_SIMULATED_OFFER",
                      },
                    })}
                  >
                    Reject
                  </button>
                </>
              ) : offer.status === "HELD" ? (
                <>
                  <button
                    type="button"
                    className="button button--primary"
                    disabled={offerActionDisabled || offerExpired}
                    onClick={() => onCommand({
                      type: "hospital_offer_action",
                      command: {
                        action: "accept",
                        resource_id: offer.id,
                        expected_version: offer.version,
                        reason_code: "SIMULATED_DESTINATION_ACCEPTED",
                      },
                    })}
                  >
                    {commandBusy === "hospital_offer_action" ? "Submitting…" : "Accept held offer"}
                  </button>
                  <button
                    type="button"
                    className="button button--danger-quiet"
                    disabled={offerActionDisabled}
                    onClick={() => onCommand({
                      type: "hospital_offer_action",
                      command: {
                        action: "reject",
                        resource_id: offer.id,
                        expected_version: offer.version,
                        reason_code: "HOSPITAL_DECLINED_SIMULATED_OFFER",
                      },
                    })}
                  >
                    Reject
                  </button>
                </>
              ) : offer.status === "ACCEPTED" ? (
                <>
                  <button
                    type="button"
                    className="button button--secondary"
                    disabled={offerActionDisabled}
                    onClick={() => onCommand({
                      type: "acknowledge_prealert",
                      command: {
                        resource_id: offer.id,
                        expected_version: offer.version,
                        reason_code: "SIMULATED_PREALERT_ACKNOWLEDGED",
                      },
                    })}
                  >
                    Acknowledge pre-alert
                  </button>
                  <button
                    type="button"
                    className="button button--primary"
                    disabled={commandBlocked || assignment === null}
                    onClick={() => {
                      if (!assignment) return;
                      onCommand({
                        type: "confirm_hospital_handoff",
                        command: {
                          resource_id: assignment.id,
                          expected_version: assignment.version,
                          reason_code: "HOSPITAL_HANDOFF_CONFIRMED",
                        },
                      });
                    }}
                  >
                    Confirm handoff
                  </button>
                  <button
                    type="button"
                    className="button button--danger-quiet"
                    disabled={offerActionDisabled}
                    onClick={() => onCommand({
                      type: "hospital_offer_action",
                      command: {
                        action: "withdraw",
                        resource_id: offer.id,
                        expected_version: offer.version,
                        reason_code: "SIMULATED_CAPACITY_CHANGE",
                      },
                    })}
                  >
                    Withdraw availability
                  </button>
                </>
              ) : null}
            </div>

            {fixtureMode ? (
              <p className="microcopy">Fixture mode is read-only. Connect the API to update this fictional offer.</p>
            ) : offer.status === "ACCEPTED" && assignment === null ? (
              <p className="microcopy">Handoff unlocks only after the matching versioned assignment reaches arrived hospital.</p>
            ) : null}
          </article>
          );
        })}
      </section>

      {!offers.length ? <EmptyState title="No scoped offers">New simulated offers will appear after allocation.</EmptyState> : null}
    </div>
  );
}
