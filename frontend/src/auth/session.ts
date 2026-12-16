import Keycloak, {
  type KeycloakInitOptions,
  type KeycloakLoginOptions,
  type KeycloakLogoutOptions,
  type KeycloakTokenParsed,
} from "keycloak-js";
import { deriveAuthenticatedIdentity } from "./claims";
import { setAccessTokenTransport, type AccessTokenTransport } from "./token";
import type { AuthSnapshot, FrontendAuthConfig } from "./types";

export interface KeycloakAdapter {
  authenticated?: boolean;
  token?: string;
  tokenParsed?: KeycloakTokenParsed;
  onAuthLogout?: () => void;
  onTokenExpired?: () => void;
  onAuthRefreshSuccess?: () => void;
  onAuthRefreshError?: () => void;
  init(options: KeycloakInitOptions): Promise<boolean>;
  login(options?: KeycloakLoginOptions): Promise<void>;
  logout(options?: KeycloakLogoutOptions): Promise<void>;
  updateToken(minValidity?: number): Promise<boolean>;
  clearToken(): void;
}

type AdapterFactory = (config: { url: string; realm: string; clientId: string }) => KeycloakAdapter;
type Listener = () => void;

export interface AuthSessionManager {
  getSnapshot(): AuthSnapshot;
  subscribe(listener: Listener): () => void;
  start(): Promise<void>;
  login(): Promise<void>;
  logout(): Promise<void>;
}

export class BrowserAuthSessionManager implements AuthSessionManager, AccessTokenTransport {
  private readonly listeners = new Set<Listener>();
  private adapter: KeycloakAdapter | null = null;
  private startPromise: Promise<void> | null = null;
  private refreshPromise: Promise<string> | null = null;
  private refreshTimer: number | null = null;
  private expiring = false;
  private snapshot: AuthSnapshot;

  constructor(
    private readonly config: FrontendAuthConfig,
    private readonly adapterFactory: AdapterFactory = (adapterConfig) => new Keycloak(adapterConfig),
  ) {
    this.snapshot = {
      mode: config.mode,
      status: "initializing",
      identity: null,
      errorCode: null,
    };
  }

  getSnapshot = (): AuthSnapshot => this.snapshot;

  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  start(): Promise<void> {
    this.startPromise ??= this.initialize();
    return this.startPromise;
  }

  async login(): Promise<void> {
    if (this.config.mode !== "oidc" || !this.adapter) return;
    await this.adapter.login({ redirectUri: this.config.redirectUri });
  }

  async logout(): Promise<void> {
    if (this.config.mode !== "oidc" || !this.adapter) return;
    setAccessTokenTransport(null);
    await this.adapter.logout({ redirectUri: this.config.redirectUri });
  }

  async getAccessToken(): Promise<string> {
    if (this.config.mode !== "oidc" || this.snapshot.status !== "authenticated") {
      throw new Error("OIDC_SESSION_REQUIRED");
    }
    this.refreshPromise ??= this.refreshAccessToken().finally(() => {
      this.refreshPromise = null;
    });
    return this.refreshPromise;
  }

  sessionRejected(): void {
    this.expireSession("OIDC_SESSION_REJECTED");
  }

  private async initialize(): Promise<void> {
    if (this.config.mode === "demo") {
      setAccessTokenTransport(null);
      this.update({ mode: "demo", status: "authenticated", identity: null, errorCode: null });
      return;
    }
    if (!this.config.keycloakUrl || !this.config.realm || !this.config.clientId) {
      this.update({ mode: "oidc", status: "error", identity: null, errorCode: "AUTH_CONFIGURATION_INVALID" });
      return;
    }
    try {
      const adapter = this.adapterFactory({
        url: this.config.keycloakUrl,
        realm: this.config.realm,
        clientId: this.config.clientId,
      });
      this.adapter = adapter;
      adapter.onAuthLogout = () => this.expireSession("OIDC_SESSION_ENDED");
      adapter.onTokenExpired = () => void this.getAccessToken().catch(() => undefined);
      adapter.onAuthRefreshSuccess = () => this.synchronizeIdentity();
      adapter.onAuthRefreshError = () => this.expireSession("OIDC_REFRESH_FAILED");
      const authenticated = await adapter.init({
        onLoad: "check-sso",
        flow: "standard",
        pkceMethod: "S256",
        responseMode: "query",
        checkLoginIframe: false,
        silentCheckSsoRedirectUri: this.config.silentCheckSsoRedirectUri,
        silentCheckSsoFallback: false,
        redirectUri: this.config.redirectUri,
      });
      if (!authenticated) {
        this.update({ mode: "oidc", status: "unauthenticated", identity: null, errorCode: null });
        return;
      }
      this.synchronizeIdentity();
      setAccessTokenTransport(this);
      this.refreshTimer = window.setInterval(() => {
        void this.getAccessToken().catch(() => undefined);
      }, 30_000);
    } catch (error) {
      const code =
        error && typeof error === "object" && "code" in error && typeof error.code === "string"
          ? error.code
          : "OIDC_INITIALIZATION_FAILED";
      this.expireSession(code, "error");
    }
  }

  private async refreshAccessToken(): Promise<string> {
    const adapter = this.adapter;
    if (!adapter) throw new Error("OIDC_SESSION_REQUIRED");
    try {
      await adapter.updateToken(45);
      this.synchronizeIdentity();
      if (!adapter.token) throw new Error("OIDC_ACCESS_TOKEN_MISSING");
      return adapter.token;
    } catch (error) {
      this.expireSession("OIDC_REFRESH_FAILED");
      throw error;
    }
  }

  private synchronizeIdentity(): void {
    if (!this.adapter?.authenticated || !this.adapter.token || !this.adapter.tokenParsed) {
      throw new Error("OIDC_SESSION_REQUIRED");
    }
    const identity = deriveAuthenticatedIdentity(this.adapter.tokenParsed, this.config);
    this.update({ mode: "oidc", status: "authenticated", identity, errorCode: null });
  }

  private expireSession(errorCode: string, status: "unauthenticated" | "error" = "unauthenticated"): void {
    if (this.expiring) return;
    this.expiring = true;
    if (this.refreshTimer !== null) {
      window.clearInterval(this.refreshTimer);
      this.refreshTimer = null;
    }
    try {
      setAccessTokenTransport(null);
      this.adapter?.clearToken();
      this.update({ mode: this.config.mode, status, identity: null, errorCode });
    } finally {
      this.expiring = false;
    }
  }

  private update(snapshot: AuthSnapshot): void {
    this.snapshot = snapshot;
    for (const listener of this.listeners) listener();
  }
}

export class FailedAuthSessionManager implements AuthSessionManager {
  private readonly snapshot: AuthSnapshot;

  constructor(errorCode = "AUTH_CONFIGURATION_INVALID") {
    this.snapshot = { mode: "oidc", status: "error", identity: null, errorCode };
  }

  getSnapshot = (): AuthSnapshot => this.snapshot;
  subscribe = (): (() => void) => () => undefined;
  async start(): Promise<void> {}
  async login(): Promise<void> {}
  async logout(): Promise<void> {}
}
