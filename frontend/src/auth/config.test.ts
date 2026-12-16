import { describe, expect, it } from "vitest";
import { readAuthConfig } from "./config";

const location = { origin: "http://localhost:5173", pathname: "/console" };

describe("browser authentication configuration", () => {
  it("keeps teaching headers behind an explicit demo mode", () => {
    expect(readAuthConfig({ VITE_AUTH_MODE: "demo" }, location)).toMatchObject({
      mode: "demo",
      issuer: null,
      redirectUri: "http://localhost:5173/console",
    });
  });

  it("derives Keycloak server and realm from the pinned issuer", () => {
    expect(
      readAuthConfig(
        {
          VITE_AUTH_MODE: "oidc",
          VITE_OIDC_ISSUER: "http://localhost:8081/realms/last-mile",
          VITE_OIDC_CLIENT_ID: "last-mile-web",
        },
        location,
      ),
    ).toMatchObject({
      mode: "oidc",
      keycloakUrl: "http://localhost:8081",
      realm: "last-mile",
      clientId: "last-mile-web",
      apiAudience: "last-mile-api",
    });
  });

  it("fails closed for malformed modes and issuer URLs", () => {
    expect(() => readAuthConfig({ VITE_AUTH_MODE: "unsafe" as "demo" }, location)).toThrow();
    expect(() =>
      readAuthConfig(
        {
          VITE_AUTH_MODE: "oidc",
          VITE_OIDC_ISSUER: "http://user:pass@localhost:8081/realms/last-mile",
          VITE_OIDC_CLIENT_ID: "last-mile-web",
        },
        location,
      ),
    ).toThrow(/forbidden/i);
    expect(() =>
      readAuthConfig(
        {
          VITE_AUTH_MODE: "oidc",
          VITE_OIDC_ISSUER: "http://identity.example.test/realms/last-mile",
          VITE_OIDC_CLIENT_ID: "last-mile-web",
        },
        location,
      ),
    ).toThrow(/HTTPS/i);
  });
});
