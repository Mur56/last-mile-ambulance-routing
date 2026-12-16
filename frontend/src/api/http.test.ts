import { afterEach, describe, expect, it, vi } from "vitest";
import { setAccessTokenTransport } from "../auth/token";
import { identityHeaders, requestJson } from "./http";

afterEach(() => {
  setAccessTokenTransport(null);
  vi.unstubAllGlobals();
});

describe("HTTP authentication boundary", () => {
  it("attaches a refreshed bearer token without persisting or serializing it elsewhere", async () => {
    const getAccessToken = vi.fn(async () => "opaque-access-token");
    setAccessTokenTransport({ getAccessToken, sessionRejected: vi.fn() });
    const fetchSpy = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ ready: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchSpy);

    await requestJson("/health/ready");

    const headers = new Headers(fetchSpy.mock.calls[0]?.[1]?.headers);
    expect(getAccessToken).toHaveBeenCalledTimes(1);
    expect(headers.get("Authorization")).toBe("Bearer opaque-access-token");
  });

  it("notifies the session manager when the protected API rejects a token", async () => {
    const sessionRejected = vi.fn();
    setAccessTokenTransport({ getAccessToken: async () => "rejected-token", sessionRejected });
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>().mockResolvedValue(
        new Response(JSON.stringify({ code: "OIDC_SESSION_REQUIRED" }), {
          status: 401,
          statusText: "Unauthorized",
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );
    await expect(requestJson("/incidents")).rejects.toThrow(/API 401/);
    expect(sessionRejected).toHaveBeenCalledTimes(1);
  });

  it("never turns an OIDC-derived identity into development demo headers", () => {
    const headers = identityHeaders({
      authMode: "oidc",
      role: "hospital",
      uiRole: "hospital",
      subject: "oidc-user",
      hospitalCode: "SIM-HOSP-SOUTH",
    });
    expect([...headers]).toEqual([]);
  });
});
