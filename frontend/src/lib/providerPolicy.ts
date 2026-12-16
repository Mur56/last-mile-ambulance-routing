import type {
  AnalysisCommand,
  ExtractionProvider,
  ProviderAvailability,
} from "../types";

// This deployment intentionally overrides the research-spec local default.
// It affects new invocations only; saved revisions retain their provider.
export const DEFAULT_NEW_INVOCATION_PROVIDER: ExtractionProvider = "openai";

export const PROVIDER_PRESENTATION: Record<
  ExtractionProvider,
  Pick<ProviderAvailability, "name" | "locality" | "policy" | "costLabel" | "latencyLabel">
> = {
  openai: {
    name: "OpenAI",
    locality: "REMOTE",
    policy: "External processing. Only server-approved, minimized synthetic text may leave the project boundary.",
    costLabel: "Metered API",
    latencyLabel: "Network dependent",
  },
  ollama: {
    name: "Ollama",
    locality: "LOCAL",
    policy: "Runs on project hardware with outbound cloud access denied.",
    costLabel: "Local compute",
    latencyLabel: "Hardware dependent",
  },
};

export function buildAnalysisCommand(
  provider: ExtractionProvider,
  incidentVersion: number,
  intakeRevision: number,
  remoteProcessingAcknowledged = false,
): AnalysisCommand {
  if (provider === "openai" && !remoteProcessingAcknowledged) {
    throw new Error(
      "OpenAI remote processing requires explicit acknowledgement for this invocation.",
    );
  }

  return {
    expected_incident_version: incidentVersion,
    expected_intake_revision: intakeRevision,
    provider,
    remote_processing_acknowledged:
      provider === "openai" && remoteProcessingAcknowledged,
  };
}

export function providerBadge(provider: ExtractionProvider): string {
  const presentation = PROVIDER_PRESENTATION[provider];
  return `${presentation.locality} — ${presentation.name}`;
}
