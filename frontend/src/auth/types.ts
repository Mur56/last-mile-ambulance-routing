import type { Role } from "../types";

export type AuthMode = "demo" | "oidc";

export type BackendRole =
  | "dispatcher"
  | "hospital"
  | "crew"
  | "researcher"
  | "auditor"
  | "admin";

export interface RoleGrant {
  uiRole: Role;
  backendRole: BackendRole;
  canMutate: boolean;
}

export interface AuthenticatedIdentity {
  subject: string;
  displayName: string;
  roles: readonly BackendRole[];
  grants: readonly RoleGrant[];
  hospitalCode?: string;
  ambulanceCode?: string;
}

export type AuthStatus = "initializing" | "authenticated" | "unauthenticated" | "error";

export interface AuthSnapshot {
  mode: AuthMode;
  status: AuthStatus;
  identity: AuthenticatedIdentity | null;
  errorCode: string | null;
}

export interface FrontendAuthConfig {
  mode: AuthMode;
  issuer: string | null;
  keycloakUrl: string | null;
  realm: string | null;
  clientId: string | null;
  apiAudience: string;
  apiClientId: string;
  redirectUri: string;
  silentCheckSsoRedirectUri: string;
}
