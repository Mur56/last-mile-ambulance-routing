import { afterEach, describe, expect, it, vi } from "vitest";
import { dashboardFixture } from "./fixtures";
import { startIntakeAnalysis } from "./client";

const intakeReadyIncident = dashboardFixture.incidents.find(
  (incident) => incident.status === "INTAKE_READY",
)!;
const dispatcherIdentity = {
  authMode: "demo",
  role: "dispatcher",
  uiRole: "dispatcher",
  subject: "test-dispatcher",
} as const;

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("analysis request boundary", () => {
  it("fails before fetch when OpenAI acknowledgement is absent", async () => {
    const fetchSpy = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchSpy);
    await expect(
      startIntakeAnalysis({
        incident: intakeReadyIncident,
        provider: "openai",
        remoteProcessingAcknowledged: false,
        fixtureMode: false,
        identity: dispatcherIdentity,
      }),
    ).rejects.toThrow(/explicit acknowledgement/i);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("fails before fetch when the incident is not ready for analysis", async () => {
    const fetchSpy = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchSpy);
    await expect(
      startIntakeAnalysis({
        incident: dashboardFixture.incidents[0]!,
        provider: "openai",
        remoteProcessingAcknowledged: true,
        fixtureMode: false,
        identity: dispatcherIdentity,
      }),
    ).rejects.toThrow(/INTAKE_READY/);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("serializes a true acknowledgement only after checked OpenAI consent", async () => {
    vi.stubGlobal("window", {
      setTimeout: vi.fn(() => 1),
      clearTimeout: vi.fn(),
    });
    const fetchSpy = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(
        JSON.stringify({
          incident_id: "incident-1",
          incident_version: 19,
          intake_revision: 3,
          selected_provider: "openai",
          provider_status: "SUCCESS",
          fallback_used: false,
          fallback_reason: null,
          extraction: {},
          requires_human_confirmation: true,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    vi.stubGlobal("fetch", fetchSpy);

    await startIntakeAnalysis({
      incident: intakeReadyIncident,
      provider: "openai",
      remoteProcessingAcknowledged: true,
      fixtureMode: false,
      identity: dispatcherIdentity,
    });

    const requestInit = fetchSpy.mock.calls[0]?.[1] as RequestInit;
    expect(JSON.parse(String(requestInit.body))).toMatchObject({
      provider: "openai",
      remote_processing_acknowledged: true,
    });
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it("does not retry a failed provider through a different provider", async () => {
    vi.stubGlobal("window", {
      setTimeout: vi.fn(() => 1),
      clearTimeout: vi.fn(),
    });
    const fetchSpy = vi.fn<typeof fetch>().mockResolvedValue(
      new Response("provider unavailable", { status: 503, statusText: "Unavailable" }),
    );
    vi.stubGlobal("fetch", fetchSpy);

    await expect(
      startIntakeAnalysis({
        incident: intakeReadyIncident,
        provider: "openai",
        remoteProcessingAcknowledged: true,
        fixtureMode: false,
        identity: dispatcherIdentity,
      }),
    ).rejects.toThrow(/API 503/);
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const requestInit = fetchSpy.mock.calls[0]?.[1] as RequestInit;
    expect(JSON.parse(String(requestInit.body)).provider).toBe("openai");
  });
});
