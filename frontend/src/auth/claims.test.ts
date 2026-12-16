import { describe, expect, it } from "vitest";
import { deriveAuthenticatedIdentity } from "./claims";
import type { FrontendAuthConfig } from "./types";

const config: FrontendAuthConfig = {
  mode: "oidc",
  issuer: "http://localhost:8081/realms/last-mile",
  keycloakUrl: "http://localhost:8081",
  realm: "last-mile",
  clientId: "last-mile-web",
  apiAudience: "last-mile-api",
  apiClientId: "last-mile-api",
  redirectUri: "http://localhost:5173/",
  silentCheckSsoRedirectUri: "http://localhost:5173/silent-check-sso.html",
};

function claims(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    iss: config.issuer,
    aud: ["account", config.apiAudience],
    azp: config.clientId,
    sub: "user-123",
    exp: 2_000_000_000,
    preferred_username: "scoped.operator",
    realm_access: { roles: ["hospital"] },
    hospital_code: "SIM-HOSP-SOUTH",
    ...overrides,
  };
}

describe("authenticated claim projection", () => {
  it("derives workspace and fictional resource scope only from supported claims", () => {
    const identity = deriveAuthenticatedIdentity(claims(), config, 1_900_000_000);
    expect(identity).toMatchObject({
      subject: "user-123",
      hospitalCode: "SIM-HOSP-SOUTH",
      roles: ["hospital"],
      grants: [{ uiRole: "hospital", backendRole: "hospital", canMutate: true }],
    });
  });

  it("does not grant a scoped role when its resource claim is absent", () => {
    expect(() =>
      deriveAuthenticatedIdentity(claims({ hospital_code: undefined }), config, 1_900_000_000),
    ).toThrow(/resource scope/i);
  });

  it("projects auditor access as research-only and read-only", () => {
    const identity = deriveAuthenticatedIdentity(
      claims({ realm_access: { roles: ["auditor", "offline_access", "unknown-role"] } }),
      config,
      1_900_000_000,
    );
    expect(identity.roles).toEqual(["auditor"]);
    expect(identity.grants).toEqual([
      { uiRole: "research", backendRole: "auditor", canMutate: false },
    ]);
  });

  it("makes an admin token's global authority explicit instead of implying resource scope", () => {
    const identity = deriveAuthenticatedIdentity(
      claims({ realm_access: { roles: ["admin", "hospital"] }, hospital_code: undefined }),
      config,
      1_900_000_000,
    );
    expect(identity.grants.map((grant) => [grant.uiRole, grant.backendRole])).toEqual([
      ["dispatcher", "admin"],
      ["hospital", "admin"],
      ["driver", "admin"],
      ["research", "admin"],
    ]);
  });

  it("accepts API client roles but rejects a wrong issuer, audience, or browser client", () => {
    const identity = deriveAuthenticatedIdentity(
      claims({
        realm_access: { roles: [] },
        resource_access: { "last-mile-api": { roles: ["crew"] } },
        ambulance_code: "SIM-AMB-101",
      }),
      config,
      1_900_000_000,
    );
    expect(identity.grants[0]).toMatchObject({ uiRole: "driver", backendRole: "crew" });

    for (const override of [
      { iss: "https://issuer.invalid/realms/last-mile" },
      { aud: "different-api" },
      { azp: "different-browser" },
    ]) {
      expect(() =>
        deriveAuthenticatedIdentity(claims(override), config, 1_900_000_000),
      ).toThrow();
    }
  });

  it("rejects expired sessions before projecting any UI role", () => {
    expect(() =>
      deriveAuthenticatedIdentity(claims({ exp: 1_899_999_999 }), config, 1_900_000_000),
    ).toThrow(/expired/i);
  });
});
