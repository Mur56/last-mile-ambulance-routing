import { dashboardFixture } from "./fixtures";
import { buildAnalysisCommand } from "../lib/providerPolicy";
import { FixtureModeMutationError } from "./commands";
import { identityHeaders, mutationHeaders, requestJson, type ApiIdentity } from "./http";
import type {
  AnalysisResult,
  DashboardData,
  DashboardLoadResult,
  ExtractionProvider,
  Incident,
} from "../types";
import type {
  CollectionEnvelope,
  RawAnalysisResult,
  RawCrewMission,
  RawEvent,
  RawExperimentRun,
  RawHospitalOffer,
  RawIncidentSnapshot,
  RawIncidentSummary,
  RawLocationCandidate,
  RawProviderStatus,
  RawReadiness,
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

function fixtureFallbackEnabled(): boolean {
  return import.meta.env.DEV || import.meta.env.VITE_ENABLE_FIXTURES === "true";
}

function cloneFixture(): DashboardData {
  if (typeof structuredClone === "function") {
    return structuredClone(dashboardFixture);
  }

  return JSON.parse(JSON.stringify(dashboardFixture)) as DashboardData;
}

/**
 * Uses the master-spec query routes. The frontend intentionally falls back as
 * one unit so it never displays a half-live, half-fixture operational state.
 */
export async function loadDashboardData(identity?: ApiIdentity): Promise<DashboardLoadResult> {
  try {
    const headers = identityHeaders(identity);
    const get = <T,>(path: string) => requestJson<T>(path, { headers });
    const role = identity?.uiRole ?? "dispatcher";
    const canReadIncidents = role === "dispatcher" || role === "hospital" || role === "driver";
    const incidentRequest = canReadIncidents
      ? get<CollectionEnvelope<RawIncidentSummary>>("/incidents?status=active&limit=30")
      : Promise.resolve<CollectionEnvelope<RawIncidentSummary>>({ items: [] });
    const canReadOffers = !identity || role === "dispatcher" || role === "hospital";
    const offerRequest = canReadOffers
      ? get<CollectionEnvelope<RawHospitalOffer>>("/hospital/me/offers")
      : Promise.resolve({ items: [] });
    const canReadCrew = !identity || role === "dispatcher" || role === "driver";
    const crewRequest = canReadCrew
      ? get<RawCrewMission | null>("/crew/me/mission")
      : Promise.resolve(null);
    const experimentRequest = role === "research"
      ? get<CollectionEnvelope<RawExperimentRun>>("/research/experiment-runs?limit=20")
      : Promise.resolve<CollectionEnvelope<RawExperimentRun>>({ items: [] });
    const providerRequest = role === "dispatcher" || role === "research"
      ? get<RawProviderStatus>("/providers")
      : Promise.resolve<RawProviderStatus | null>(null);
    const readinessRequest = get<RawReadiness>("/health/ready");
    const simulationRequest = get<RawSimulationStatus>("/simulation/status");

    const incidentDetailRequest = incidentRequest.then((incidentResult) =>
      Promise.all(
        incidentResult.items.map(async (summary) => {
          const incidentId = encodeURIComponent(summary.id);
          const [snapshot, eventResult] = await Promise.all([
            get<RawIncidentSnapshot>(`/incidents/${incidentId}/snapshot`),
            get<CollectionEnvelope<RawEvent>>(
              `/incidents/${incidentId}/events?after_sequence=0`,
            ),
          ]);
          const phrase = snapshot.incident.extraction?.location_phrase.value.trim();
          const candidates = role === "dispatcher" && phrase && !snapshot.incident.confirmed_intake
            ? (
                await get<CollectionEnvelope<RawLocationCandidate>>(
                  `/locations/candidates?phrase=${encodeURIComponent(phrase)}`,
                )
              ).items
            : [];
          return mapIncident(summary, snapshot, eventResult.items, candidates);
        }),
      ),
    );

    const offerDetailRequest = offerRequest.then((offerResult) =>
      Promise.all(
        offerResult.items.map((offer) =>
          get<RawHospitalOffer>(`/hospital/offers/${encodeURIComponent(offer.id)}`),
        ),
      ),
    );

    const [incidents, offers, crewMission, experimentResult, providerResult, readiness, simulation] =
      await Promise.all([
        incidentDetailRequest,
        offerDetailRequest,
        crewRequest,
        experimentRequest,
        providerRequest,
        readinessRequest,
        simulationRequest,
      ]);

    return {
      source: "api",
      warning: null,
      data: {
        incidents,
        hospitalOffers: offers.map(mapHospitalOffer),
        crewMission: mapCrewMission(crewMission),
        experimentRuns: experimentResult.items.map(mapExperimentRun),
        providers: providerResult ? mapProviderAvailability(providerResult) : [],
        health: mapServiceHealth(readiness, simulation),
      },
    };
  } catch (error) {
    if (!fixtureFallbackEnabled()) {
      throw error;
    }

    const reason = error instanceof Error ? error.message : "Unknown API error";
    return {
      source: "fixture",
      warning: `Development fixtures are active because the API was unavailable (${reason}).`,
      data: cloneFixture(),
    };
  }
}

export interface StartAnalysisInput {
  incident: Incident;
  provider: ExtractionProvider;
  remoteProcessingAcknowledged: boolean;
  fixtureMode: boolean;
  identity: ApiIdentity;
}

/**
 * Executes exactly the provider selected by the operator. This function has
 * no alternate-provider branch: an OpenAI failure never calls Ollama, and an
 * Ollama failure never calls OpenAI.
 */
export async function startIntakeAnalysis({
  incident,
  provider,
  remoteProcessingAcknowledged,
  fixtureMode,
  identity,
}: StartAnalysisInput): Promise<AnalysisResult> {
  if (incident.status !== "INTAKE_READY" || incident.currentIntake.revision < 1) {
    throw new Error(
      "Intake analysis is allowed only for an INTAKE_READY incident with a current revision.",
    );
  }
  const command = buildAnalysisCommand(
    provider,
    incident.version,
    incident.currentIntake.revision,
    remoteProcessingAcknowledged,
  );

  if (fixtureMode) {
    throw new FixtureModeMutationError();
  }

  const incidentId = encodeURIComponent(incident.id);
  const result = await requestJson<RawAnalysisResult>(
    `/incidents/${incidentId}/intake/actions/analyze`,
    {
      method: "POST",
      headers: mutationHeaders(identity, incident.version),
      body: JSON.stringify(command),
    },
  );
  return mapAnalysisResult(result);
}
