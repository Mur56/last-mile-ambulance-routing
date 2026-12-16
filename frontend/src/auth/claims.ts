import type { KeycloakTokenParsed } from "keycloak-js";
import type {
  AuthenticatedIdentity,
  BackendRole,
  FrontendAuthConfig,
  RoleGrant,
} from "./types";

const ALLOWED_ROLES = new Set<BackendRole>([
  "dispatcher",
  "hospital",
  "crew",
  "researcher",
  "auditor",
  "admin",
]);

export class ClaimValidationError extends Error {
  readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = "ClaimValidationError";
    this.code = code;
  }
}

function record(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function stringClaim(value: unknown, maxLength = 200): string | null {
  return typeof value === "string" && value.length > 0 && value.length <= maxLength
    ? value
    : null;
}

function resourceCode(value: unknown): string | undefined {
  const candidate = stringClaim(value, 128);
  return candidate && /^[A-Za-z0-9][A-Za-z0-9._:-]*$/.test(candidate)
    ? candidate
    : undefined;
}

function roleValues(value: unknown): string[] {
  const source = record(value);
  const roles = source?.roles;
  return Array.isArray(roles) ? roles.filter((role): role is string => typeof role === "string") : [];
}

function extractRoles(claims: Record<string, unknown>, apiClientId: string): BackendRole[] {
  const roles = new Set<string>(roleValues(claims.realm_access));
  const resources = record(claims.resource_access);
  for (const role of roleValues(resources?.[apiClientId])) roles.add(role);
  return [...roles]
    .filter((role): role is BackendRole => ALLOWED_ROLES.has(role as BackendRole))
    .sort();
}

function hasAudience(value: unknown, expected: string): boolean {
  return value === expected || (Array.isArray(value) && value.includes(expected));
}

function grantsFor(
  roles: readonly BackendRole[],
  hospitalCode: string | undefined,
  ambulanceCode: string | undefined,
): RoleGrant[] {
  const has = (role: BackendRole) => roles.includes(role);
  const admin = has("admin");
  if (admin) {
    return [
      { uiRole: "dispatcher", backendRole: "admin", canMutate: true },
      { uiRole: "hospital", backendRole: "admin", canMutate: true },
      { uiRole: "driver", backendRole: "admin", canMutate: true },
      { uiRole: "research", backendRole: "admin", canMutate: true },
    ];
  }
  const grants: RoleGrant[] = [];
  if (has("dispatcher")) {
    grants.push({ uiRole: "dispatcher", backendRole: "dispatcher", canMutate: true });
  }
  if (has("hospital") && hospitalCode) {
    grants.push({ uiRole: "hospital", backendRole: "hospital", canMutate: true });
  }
  if (has("crew") && ambulanceCode) {
    grants.push({ uiRole: "driver", backendRole: "crew", canMutate: true });
  }
  if (has("researcher") || has("auditor")) {
    const backendRole = has("researcher") ? "researcher" : "auditor";
    grants.push({ uiRole: "research", backendRole, canMutate: backendRole !== "auditor" });
  }
  return grants;
}

export function deriveAuthenticatedIdentity(
  tokenClaims: KeycloakTokenParsed | Record<string, unknown> | undefined,
  config: FrontendAuthConfig,
  nowSeconds = Math.floor(Date.now() / 1_000),
): AuthenticatedIdentity {
  const claims = record(tokenClaims);
  if (!claims || config.mode !== "oidc" || !config.issuer || !config.clientId) {
    throw new ClaimValidationError("TOKEN_CLAIMS_INVALID", "OIDC token claims are unavailable.");
  }
  if (claims.iss !== config.issuer || !hasAudience(claims.aud, config.apiAudience)) {
    throw new ClaimValidationError("TOKEN_AUDIENCE_OR_ISSUER_INVALID", "The token is not for this deployment.");
  }
  if (claims.azp !== config.clientId) {
    throw new ClaimValidationError("TOKEN_CLIENT_INVALID", "The token was not issued to this browser client.");
  }
  const expiry = typeof claims.exp === "number" ? claims.exp : 0;
  if (!Number.isSafeInteger(expiry) || expiry <= nowSeconds) {
    throw new ClaimValidationError("TOKEN_EXPIRED", "The authenticated session has expired.");
  }
  const subject = stringClaim(claims.sub);
  if (!subject) {
    throw new ClaimValidationError("TOKEN_SUBJECT_INVALID", "The token has no valid subject.");
  }
  const roles = extractRoles(claims, config.apiClientId);
  if (!roles.length) {
    throw new ClaimValidationError("TOKEN_ROLE_REQUIRED", "No supported application role was granted.");
  }
  const hospitalCode = resourceCode(claims.hospital_code);
  const ambulanceCode = resourceCode(claims.ambulance_code);
  const grants = grantsFor(roles, hospitalCode, ambulanceCode);
  if (!grants.length) {
    throw new ClaimValidationError(
      "RESOURCE_SCOPE_REQUIRED",
      "The token role has no usable fictional resource scope.",
    );
  }
  const displayName =
    stringClaim(claims.preferred_username, 100) ??
    stringClaim(claims.name, 100) ??
    `Session ${subject.slice(0, 8)}`;
  return {
    subject,
    displayName,
    roles,
    grants,
    ...(hospitalCode ? { hospitalCode } : {}),
    ...(ambulanceCode ? { ambulanceCode } : {}),
  };
}
