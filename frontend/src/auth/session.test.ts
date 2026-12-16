import { afterEach, describe, expect, it, vi } from "vitest";
import type { KeycloakInitOptions, KeycloakTokenParsed } from "keycloak-js";
import { BrowserAuthSessionManager, type KeycloakAdapter } from "./session";
import { setAccessTokenTransport } from "./token";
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

class FakeKeycloak implements KeycloakAdapter {
  authenticated = true;
  token = "memory-only-token";
  tokenParsed: KeycloakTokenParsed = {
    iss: config.issuer!,
    aud: config.apiAudience,
    azp: config.clientId!,
    sub: "dispatcher-1",
    exp: 2_000_000_000,
    realm_access: { roles: ["dispatcher"] },
  };
  onAuthLogout?: () => void;
  onTokenExpired?: () => void;
  onAuthRefreshSuccess?: () => void;
  onAuthRefreshError?: () => void;
  initOptions: KeycloakInitOptions | null = null;
  updateToken = vi.fn(async () => false);
  clearToken = vi.fn();
  login = vi.fn(async () => undefined);
  logout = vi.fn(async () => undefined);

  async init(options: KeycloakInitOptions): Promise<boolean> {
    this.initOptions = options;
    return true;
  }
}

afterEach(() => {
  setAccessTokenTransport(null);
  vi.unstubAllGlobals();
});

describe("OIDC session lifecycle", () => {
  it("initializes standard Authorization Code + S256 PKCE and refreshes before API use", async () => {
    vi.stubGlobal("window", {
      setInterval: vi.fn(() => 12),
      clearInterval: vi.fn(),
    });
    const adapter = new FakeKeycloak();
    const manager = new BrowserAuthSessionManager(config, () => adapter);
    await manager.start();

    expect(adapter.initOptions).toMatchObject({
      onLoad: "check-sso",
      flow: "standard",
      pkceMethod: "S256",
      checkLoginIframe: false,
      silentCheckSsoFallback: false,
    });
    expect(manager.getSnapshot()).toMatchObject({
      mode: "oidc",
      status: "authenticated",
      identity: { subject: "dispatcher-1", grants: [{ uiRole: "dispatcher" }] },
    });
    await expect(manager.getAccessToken()).resolves.toBe("memory-only-token");
    expect(adapter.updateToken).toHaveBeenCalledWith(45);
  });

  it("clears in-memory authentication when refresh fails", async () => {
    vi.stubGlobal("window", {
      setInterval: vi.fn(() => 12),
      clearInterval: vi.fn(),
    });
    const adapter = new FakeKeycloak();
    adapter.updateToken.mockRejectedValueOnce(new Error("refresh rejected"));
    const manager = new BrowserAuthSessionManager(config, () => adapter);
    await manager.start();
    await expect(manager.getAccessToken()).rejects.toThrow(/refresh rejected/);
    expect(manager.getSnapshot()).toMatchObject({
      status: "unauthenticated",
      identity: null,
      errorCode: "OIDC_REFRESH_FAILED",
    });
    expect(adapter.clearToken).toHaveBeenCalled();
  });
});
