import { describe, expect, it } from "vitest";
import {
  buildAnalysisCommand,
  DEFAULT_NEW_INVOCATION_PROVIDER,
  providerBadge,
} from "./providerPolicy";

describe("provider policy", () => {
  it("defaults new invocations to the deployment-selected OpenAI path", () => {
    expect(DEFAULT_NEW_INVOCATION_PROVIDER).toBe("openai");
    expect(providerBadge(DEFAULT_NEW_INVOCATION_PROVIDER)).toBe("REMOTE — OpenAI");
  });

  it("keeps Ollama selected and can never mark it as remote acknowledged", () => {
    expect(buildAnalysisCommand("ollama", 8, 3)).toEqual({
      expected_incident_version: 8,
      expected_intake_revision: 3,
      provider: "ollama",
      remote_processing_acknowledged: false,
    });

    expect(buildAnalysisCommand("ollama", 8, 3, true).remote_processing_acknowledged).toBe(false);
  });

  it("blocks OpenAI before a request can be built without explicit acknowledgement", () => {
    expect(() => buildAnalysisCommand("openai", 8, 3)).toThrow(
      /explicit acknowledgement/i,
    );
  });

  it("sends a true acknowledgement only for checked OpenAI work", () => {
    expect(buildAnalysisCommand("openai", 8, 3, true)).toEqual({
      expected_incident_version: 8,
      expected_intake_revision: 3,
      provider: "openai",
      remote_processing_acknowledged: true,
    });
  });
});
