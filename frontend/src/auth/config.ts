import type { FrontendAuthConfig } from "./types";

export class AuthConfigurationError extends Error {
  readonly code = "AUTH_CONFIGURATION_INVALID";

  constructor(message: string) {
    super(message);
    this.name = "AuthConfigurationError";
  }
}

type AuthEnvironment = Pick<
  ImportMetaEnv,
  | "VITE_AUTH_MODE"
  | "VITE_OIDC_ISSUER"
  | "VITE_OIDC_CLIENT_ID"
  | "VITE_OIDC_API_AUDIENCE"
  | "VITE_OIDC_API_CLIENT_ID"
>;

interface BrowserLocation {
  origin: string;
  pathname: string;
}

function requiredIdentifier(value: string | undefined, label: string): string {
  const normalized = value?.trim();
  if (!normalized || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(normalized)) {
    throw new AuthConfigurationError(`${label} is missing or invalid.`);
  }
  return normalized;
}

function parseIssuer(raw: string | undefined): {
  issuer: string;
  keycloakUrl: string;
  realm: string;
} {
  let url: URL;
  try {
    url = new URL(raw ?? "");
  } catch {
    throw new AuthConfigurationError("VITE_OIDC_ISSUER must be an absolute URL.");
  }
  if (
    !["http:", "https:"].includes(url.protocol) ||
    url.username ||
    url.password ||
    url.search ||
    url.hash
  ) {
    throw new AuthConfigurationError("VITE_OIDC_ISSUER contains a forbidden URL component.");
  }
  if (
    url.protocol === "http:" &&
    !["localhost", "127.0.0.1", "[::1]", "::1"].includes(url.hostname.toLowerCase())
  ) {
    throw new AuthConfigurationError("A non-loopback OIDC issuer must use HTTPS.");
  }
  const normalizedPath = url.pathname.replace(/\/+$/, "");
  const marker = normalizedPath.lastIndexOf("/realms/");
  if (marker < 0) {
    throw new AuthConfigurationError("VITE_OIDC_ISSUER must end in /realms/<realm>.");
  }
  const realm = decodeURIComponent(normalizedPath.slice(marker + "/realms/".length));
  if (!realm || realm.includes("/")) {
    throw new AuthConfigurationError("VITE_OIDC_ISSUER has an invalid realm path.");
  }
  const basePath = normalizedPath.slice(0, marker);
  const keycloakUrl = `${url.origin}${basePath}`.replace(/\/$/, "");
  return {
    issuer: `${url.origin}${normalizedPath}`,
    keycloakUrl,
    realm,
  };
}

export function readAuthConfig(
  environment: AuthEnvironment = import.meta.env,
  location: BrowserLocation = window.location,
): FrontendAuthConfig {
  const rawMode = environment.VITE_AUTH_MODE?.trim() || "demo";
  if (rawMode !== "demo" && rawMode !== "oidc") {
    throw new AuthConfigurationError("VITE_AUTH_MODE must be either demo or oidc.");
  }
  const redirectUri = `${location.origin}${location.pathname}`;
  const apiAudience = requiredIdentifier(
    environment.VITE_OIDC_API_AUDIENCE || "last-mile-api",
    "VITE_OIDC_API_AUDIENCE",
  );
  const apiClientId = requiredIdentifier(
    environment.VITE_OIDC_API_CLIENT_ID || "last-mile-api",
    "VITE_OIDC_API_CLIENT_ID",
  );
  const common = {
    mode: rawMode,
    apiAudience,
    apiClientId,
    redirectUri,
    silentCheckSsoRedirectUri: `${location.origin}/silent-check-sso.html`,
  } as const;

  if (rawMode === "demo") {
    return {
      ...common,
      issuer: null,
      keycloakUrl: null,
      realm: null,
      clientId: null,
    };
  }

  const issuer = parseIssuer(environment.VITE_OIDC_ISSUER);
  return {
    ...common,
    ...issuer,
    clientId: requiredIdentifier(environment.VITE_OIDC_CLIENT_ID, "VITE_OIDC_CLIENT_ID"),
  };
}
