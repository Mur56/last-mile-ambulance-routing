import { afterEach, describe, expect, it, vi } from "vitest";
import {
  createExperiment,
  createTypedIncident,
  performCrewAction,
  sendCrewTelemetry,
  updateHospitalChecklist,
} from "./commands";

afterEach(() => {
  vi.unstubAllGlobals();
});

const crewContext = {
  fixtureMode: false,
  identity: {
    authMode: "demo",
    role: "crew",
    uiRole: "driver",
    subject: "crew-test",
    ambulanceCode: "SIM-AMB-101",
  },
} as const;

describe("versioned mutation boundary", () => {
  it("blocks fixture mutations before fetch", async () => {
    const fetchSpy = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchSpy);
    await expect(
      createExperiment(
        {
          experiment_type: "intake",
          seed: 20260801,
          repetitions: 10,
          manifest: { dataset: "synthetic-test" },
        },
        {
          fixtureMode: true,
          identity: {
            authMode: "demo",
            role: "researcher",
            uiRole: "research",
            subject: "research-test",
          },
        },
      ),
    ).rejects.toThrow(/read-only/i);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("sends canonical crew action fields with idempotency, scope, and If-Match", async () => {
    const fetchSpy = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ state: "EN_ROUTE_SCENE", version: 4 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchSpy);

    await performCrewAction(
      {
        resource_id: "assignment-1",
        expected_version: 3,
        action: "acknowledge",
      },
      crewContext,
    );

    const init = fetchSpy.mock.calls[0]?.[1] as RequestInit;
    const headers = new Headers(init.headers);
    expect(JSON.parse(String(init.body))).toEqual({
      expected_version: 3,
    });
    expect(headers.get("Idempotency-Key")).toBeTruthy();
    expect(headers.get("If-Match")).toBe('"3"');
    expect(headers.get("X-Demo-Role")).toBe("crew");
    expect(headers.get("X-Demo-Ambulance")).toBe("SIM-AMB-101");
  });

  it("keeps telemetry idempotent without inventing an unsupported version header", async () => {
    const fetchSpy = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ code: "SIM-AMB-101" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchSpy);
    await sendCrewTelemetry(
      { assignment_id: "assignment-1", latitude: 19.01, longitude: 72.85, speed_kmh: 32 },
      crewContext,
    );
    const headers = new Headers(fetchSpy.mock.calls[0]?.[1]?.headers);
    expect(headers.get("Idempotency-Key")).toBeTruthy();
    expect(headers.has("If-Match")).toBe(false);
  });

  it("uses the checklist item version for PATCH concurrency", async () => {
    const fetchSpy = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ acknowledged: true, version: 8 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchSpy);
    await updateHospitalChecklist(
      {
        resource_id: "check-1",
        expected_version: 7,
        acknowledged: true,
        reason_code: "READINESS_CONFIRMED",
      },
      {
        fixtureMode: false,
        identity: {
          authMode: "demo",
          role: "hospital",
          uiRole: "hospital",
          subject: "hospital-test",
          hospitalCode: "SIM-HOSP-SOUTH",
        },
      },
    );
    const init = fetchSpy.mock.calls[0]?.[1] as RequestInit;
    expect(init.method).toBe("PATCH");
    expect(new Headers(init.headers).get("If-Match")).toBe('"7"');
    expect(JSON.parse(String(init.body))).toMatchObject({ expected_version: 7 });
  });

  it("creates a typed incident then submits text at the returned aggregate version", async () => {
    const fetchSpy = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ id: "incident-1", version: 1 }), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ id: "incident-1", version: 2 }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    vi.stubGlobal("fetch", fetchSpy);

    await createTypedIncident(
      {
        scenario_id: "sim-web-test",
        client_timezone: "Asia/Kolkata",
        text: "A fully synthetic incident near the fictional library.",
      },
      {
        fixtureMode: false,
        identity: {
          authMode: "demo",
          role: "dispatcher",
          uiRole: "dispatcher",
          subject: "dispatcher-test",
        },
      },
    );

    expect(fetchSpy).toHaveBeenCalledTimes(2);
    const createBody = JSON.parse(String(fetchSpy.mock.calls[0]?.[1]?.body));
    const textBody = JSON.parse(String(fetchSpy.mock.calls[1]?.[1]?.body));
    expect(createBody).toMatchObject({ source_mode: "text", scenario_id: "sim-web-test" });
    expect(textBody).toEqual({
      expected_incident_version: 1,
      text: "A fully synthetic incident near the fictional library.",
    });
    expect(new Headers(fetchSpy.mock.calls[1]?.[1]?.headers).get("If-Match")).toBe('"1"');
  });
});
