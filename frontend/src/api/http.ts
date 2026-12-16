import { attachBearerToken, notifySessionRejected } from "../auth/token";
import type { AuthMode, BackendRole } from "../auth/types";
import type { Role } from "../types";

export type { BackendRole } from "../auth/types";

export interface ApiIdentity {
  authMode: AuthMode;
  role: BackendRole;
  uiRole: Role;
  subject: string;
  hospitalCode?: string;
  ambulanceCode?: string;
}

interface ProblemDetails {
  code?: string;
  detail?: string;
  current_version?: number;
}

export class ApiRequestError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly currentVersion: number | null;

  constructor(status: number, statusText: string, problem?: ProblemDetails) {
    super(problem?.detail || `API ${status} ${statusText}`);
    this.name = "ApiRequestError";
    this.status = status;
    this.code = problem?.code ?? null;
    this.currentVersion = problem?.current_version ?? null;
  }
}

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "/api/v1").replace(/\/$/, "");
const REQUEST_TIMEOUT_MS = 8_000;
const DEMO_HEADERS_ENABLED = (import.meta.env.VITE_AUTH_MODE ?? "demo") === "demo";

function randomId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return `web-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export function identityHeaders(identity?: ApiIdentity): Headers {
  const headers = new Headers();
  if (!identity || identity.authMode !== "demo" || !DEMO_HEADERS_ENABLED || !import.meta.env.DEV) {
    return headers;
  }
  headers.set("X-Demo-Role", identity.role);
  headers.set("X-Demo-Subject", identity.subject);
  if (identity.hospitalCode) headers.set("X-Demo-Hospital", identity.hospitalCode);
  if (identity.ambulanceCode) headers.set("X-Demo-Ambulance", identity.ambulanceCode);
  return headers;
}

export function mutationHeaders(identity: ApiIdentity, expectedVersion?: number): Headers {
  const headers = identityHeaders(identity);
  headers.set("Idempotency-Key", randomId());
  if (expectedVersion !== undefined) headers.set("If-Match", `"${expectedVersion}"`);
  return headers;
}

export async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timeout = globalThis.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  const headers = new Headers(init?.headers);
  headers.set("Accept", "application/json");
  if (init?.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  await attachBearerToken(headers);

  try {
    const response = await fetch(`${API_BASE}${path}`, {
      ...init,
      credentials: "include",
      signal: controller.signal,
      headers,
    });
    if (!response.ok) {
      if (response.status === 401) notifySessionRejected();
      let problem: ProblemDetails | undefined;
      try {
        problem = (await response.json()) as ProblemDetails;
      } catch {
        problem = undefined;
      }
      throw new ApiRequestError(response.status, response.statusText, problem);
    }
    return (await response.json()) as T;
  } finally {
    globalThis.clearTimeout(timeout);
  }
}
