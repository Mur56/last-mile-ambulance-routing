import { useEffect, useMemo, useRef, useState } from "react";
import { loadDashboardData, startIntakeAnalysis } from "./api/client";
import {
  executeDashboardCommand,
  type DashboardCommand,
} from "./api/commands";
import type { ApiIdentity } from "./api/http";
import { useAuth } from "./auth/AuthContext";
import type { AuthenticatedIdentity, AuthMode } from "./auth/types";
import { SimulationBanner } from "./components/SimulationBanner";
import { formatClock, StatusPill } from "./components/Ui";
import { useIncidentEvents } from "./hooks/useIncidentEvents";
import { DEFAULT_NEW_INVOCATION_PROVIDER, providerBadge } from "./lib/providerPolicy";
import type {
  DashboardLoadResult,
  DashboardData,
  ExtractionProvider,
  Incident,
  Role,
} from "./types";
import { DispatcherView } from "./views/DispatcherView";
import { DriverView } from "./views/DriverView";
import { HospitalView } from "./views/HospitalView";
import { ResearchView } from "./views/ResearchView";

const ROLE_OPTIONS: Array<{ id: Role; label: string; short: string; description: string }> = [
  { id: "dispatcher", label: "Dispatcher", short: "D", description: "Intake, allocation, and mission oversight" },
  { id: "hospital", label: "Hospital", short: "H", description: "Offers, capacity, and readiness" },
  { id: "driver", label: "Driver / crew", short: "C", description: "Scoped route and phase confirmation" },
  { id: "research", label: "Research / admin", short: "R", description: "Experiments and assurance evidence" },
];

function roleFromLocation(allowedRoles: readonly Role[]): Role {
  const value = new URLSearchParams(window.location.search).get("role");
  return allowedRoles.includes(value as Role) ? (value as Role) : (allowedRoles[0] ?? "dispatcher");
}

function demoIdentityForRole(role: Role, data?: DashboardData): ApiIdentity {
  if (role === "hospital") {
    return {
      authMode: "demo",
      role: "hospital",
      uiRole: "hospital",
      subject: "web-hospital-coordinator",
      hospitalCode:
        data?.hospitalOffers[0]?.hospitalCode ??
        import.meta.env.VITE_DEMO_HOSPITAL_CODE ??
        "SIM-HOSP-SOUTH",
    };
  }
  if (role === "driver") {
    return {
      authMode: "demo",
      role: "crew",
      uiRole: "driver",
      subject: "web-simulated-crew",
      ambulanceCode:
        data?.crewMission?.ambulanceCode ??
        import.meta.env.VITE_DEMO_AMBULANCE_CODE ??
        "SIM-AMB-101",
    };
  }
  if (role === "research") {
    return { authMode: "demo", role: "researcher", uiRole: "research", subject: "web-researcher" };
  }
  return { authMode: "demo", role: "dispatcher", uiRole: "dispatcher", subject: "web-dispatcher" };
}

function oidcIdentityForRole(role: Role, identity: AuthenticatedIdentity): ApiIdentity {
  const grant = identity.grants.find((candidate) => candidate.uiRole === role);
  if (!grant) throw new Error("ROLE_NOT_GRANTED");
  return {
    authMode: "oidc",
    role: grant.backendRole,
    uiRole: role,
    subject: identity.subject,
    ...(identity.hospitalCode ? { hospitalCode: identity.hospitalCode } : {}),
    ...(identity.ambulanceCode ? { ambulanceCode: identity.ambulanceCode } : {}),
  };
}

function initials(value: string): string {
  const parts = value.trim().split(/\s+/).filter(Boolean);
  return (parts.length > 1 ? `${parts[0]![0]}${parts.at(-1)![0]}` : value.slice(0, 2)).toUpperCase();
}

function commandLabel(action: DashboardCommand): string {
  return action.type.replaceAll("_", " ");
}

function AuthGate({
  kind,
  onLogin,
}: {
  kind: "loading" | "login" | "error";
  onLogin(): void;
}) {
  return (
    <div className="app-shell">
      <SimulationBanner />
      <main className="app-main auth-gate">
        {kind === "loading" ? (
          <div className="loading-state" role="status"><span className="spinner" aria-hidden="true" /><strong>Checking the authenticated session...</strong></div>
        ) : kind === "login" ? (
          <div className="error-state">
            <strong>Authenticated session required</strong>
            <p>Sign in through the configured local Keycloak realm. Tokens remain in browser memory and are sent only to the protected API.</p>
            <button type="button" className="button button--primary" onClick={onLogin}>Sign in with Keycloak</button>
          </div>
        ) : (
          <div className="error-state" role="alert">
            <strong>Authentication could not start</strong>
            <p>Check the OIDC issuer, client, redirect URI, and browser console. Demo headers were not enabled as a fallback.</p>
          </div>
        )}
      </main>
    </div>
  );
}

interface DashboardAppProps {
  authMode: AuthMode;
  authenticatedIdentity: AuthenticatedIdentity | null;
  onLogout(): Promise<void>;
}

function DashboardApp({ authMode, authenticatedIdentity, onLogout }: DashboardAppProps) {
  const availableRoles = useMemo(
    () => authMode === "demo"
      ? ROLE_OPTIONS
      : ROLE_OPTIONS.filter((option) =>
          authenticatedIdentity?.grants.some((grant) => grant.uiRole === option.id),
        ),
    [authMode, authenticatedIdentity],
  );
  const [role, setRole] = useState<Role>(() => roleFromLocation(availableRoles.map((item) => item.id)));
  const [loadResult, setLoadResult] = useState<DashboardLoadResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selectedIncidentId, setSelectedIncidentId] = useState<string | null>(null);
  const [newInvocationProvider, setNewInvocationProvider] = useState<ExtractionProvider>(
    DEFAULT_NEW_INVOCATION_PROVIDER,
  );
  const [remoteProcessingAcknowledged, setRemoteProcessingAcknowledged] = useState(false);
  const [analysisBusy, setAnalysisBusy] = useState(false);
  const [commandBusy, setCommandBusy] = useState<string | null>(null);
  const refreshSequence = useRef(0);
  const foregroundRefresh = useRef(0);
  const [announcement, setAnnouncement] = useState(
    "OpenAI is selected for new invocations in this deployment. Existing revisions are unchanged.",
  );

  function identityForRole(targetRole: Role, data?: DashboardData): ApiIdentity {
    if (authMode === "demo") return demoIdentityForRole(targetRole, data);
    if (!authenticatedIdentity) throw new Error("OIDC_SESSION_REQUIRED");
    return oidcIdentityForRole(targetRole, authenticatedIdentity);
  }

  async function refresh(targetRole: Role = role, showLoading = true) {
    const requestSequence = ++refreshSequence.current;
    if (showLoading) {
      foregroundRefresh.current = requestSequence;
      setLoading(true);
    }
    setLoadError(null);
    setRemoteProcessingAcknowledged(false);
    try {
      const result = await loadDashboardData(identityForRole(targetRole, loadResult?.data));
      if (requestSequence !== refreshSequence.current) return;
      setLoadResult(result);
      setSelectedIncidentId((current) =>
        current && result.data.incidents.some((incident) => incident.id === current)
          ? current
          : result.data.incidents[0]?.id ?? null,
      );
      setNewInvocationProvider((current) => {
        const currentAvailability = result.data.providers.find((item) => item.id === current);
        return currentAvailability?.ready
          ? current
          : result.data.providers.find((item) => item.selected && item.ready)?.id ??
              result.data.providers.find((item) => item.ready)?.id ??
              current;
      });
    } catch (error) {
      if (requestSequence === refreshSequence.current) {
        setLoadError(error instanceof Error ? error.message : "Unable to load the simulation console.");
      }
    } finally {
      if (showLoading && foregroundRefresh.current === requestSequence) setLoading(false);
    }
  }

  useEffect(() => {
    void refresh(role);
    // Initial role is derived once from the URL; subsequent role changes refresh explicitly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const activeRole = useMemo(
    () => availableRoles.find((option) => option.id === role) ?? availableRoles[0]!,
    [availableRoles, role],
  );

  const roleGrant = authenticatedIdentity?.grants.find((grant) => grant.uiRole === role);
  const canMutate = authMode === "demo" || Boolean(roleGrant?.canMutate);

  const eventState = useIncidentEvents({
    authMode,
    enabled: loadResult?.source === "api" && role !== "research",
    incidentId: selectedIncidentId,
    onAuthoritativeRefresh: async () => refresh(role, false),
  });

  useEffect(() => {
    if (
      authMode !== "oidc"
      || eventState.phase === "subscribed"
      || eventState.phase === "idle"
      || loadResult?.source !== "api"
    ) return;
    const polling = window.setInterval(() => {
      void refresh(role, false);
    }, 15_000);
    return () => window.clearInterval(polling);
    // `refresh` intentionally reads the latest render through this effect's role/load dependencies.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [authMode, eventState.phase, loadResult?.source, role]);

  function changeRole(nextRole: Role) {
    if (!availableRoles.some((option) => option.id === nextRole)) {
      setAnnouncement("That workspace is not granted by the authenticated token.");
      return;
    }
    setRole(nextRole);
    const url = new URL(window.location.href);
    url.searchParams.set("role", nextRole);
    window.history.replaceState({}, "", url);
    setRemoteProcessingAcknowledged(false);
    setAnnouncement(`${ROLE_OPTIONS.find((option) => option.id === nextRole)?.label ?? nextRole} view opened.`);
    void refresh(nextRole);
  }

  function changeProvider(provider: ExtractionProvider) {
    setNewInvocationProvider(provider);
    setRemoteProcessingAcknowledged(false);
    setAnnouncement(
      `${providerBadge(provider)} selected for new invocations only. No existing result was changed.`,
    );
  }

  function demoAction(message: string) {
    setAnnouncement(`${message} No real-world action was performed.`);
  }

  async function runCommand(action: DashboardCommand) {
    if (!loadResult || commandBusy) return;
    if (!canMutate) {
      setAnnouncement(`${commandLabel(action)} was blocked because this authenticated role is read-only.`);
      return;
    }
    setCommandBusy(action.type);
    try {
      await executeDashboardCommand(action, {
        fixtureMode: loadResult.source === "fixture",
        identity: identityForRole(role, loadResult.data),
      });
      setAnnouncement(
        `${commandLabel(action)} completed in the academic simulation. The authoritative read model was refreshed.`,
      );
      await refresh(role);
    } catch (error) {
      const reason = error instanceof Error ? error.message : "Unknown command failure";
      setAnnouncement(`${commandLabel(action)} was not completed: ${reason}`);
      // A timed-out or multi-step command can still have committed server-side.
      // Re-read the authoritative model so a partial typed-intake creation or a
      // concurrent version change is visible before the operator retries.
      if (loadResult.source === "api") await refresh(role);
    } finally {
      setCommandBusy(null);
    }
  }

  function selectIncident(incidentId: string) {
    setSelectedIncidentId(incidentId);
    setRemoteProcessingAcknowledged(false);
  }

  async function analyze(incident: Incident) {
    if (!loadResult) return;
    if (!canMutate) {
      setAnnouncement("Analysis was not started because this authenticated role is read-only.");
      return;
    }
    if (incident.status !== "INTAKE_READY") {
      setAnnouncement(
        `Analysis was not started. ${incident.reference} is ${incident.status}; the backend accepts analysis only from INTAKE_READY.`,
      );
      return;
    }
    if (newInvocationProvider === "openai" && !remoteProcessingAcknowledged) {
      setAnnouncement(
        "OpenAI was not called. A fresh acknowledgement of REMOTE processing is required for this invocation.",
      );
      return;
    }
    const acknowledgedForThisInvocation = remoteProcessingAcknowledged;
    setRemoteProcessingAcknowledged(false);
    setAnalysisBusy(true);
    try {
      const result = await startIntakeAnalysis({
        incident,
        provider: newInvocationProvider,
        remoteProcessingAcknowledged: acknowledgedForThisInvocation,
        fixtureMode: loadResult.source === "fixture",
        identity: identityForRole("dispatcher", loadResult.data),
      });
      if (result.fallbackUsed) {
        setAnnouncement(
          `${providerBadge(result.provider)} returned ${result.providerStatus}. A deterministic baseline was used within the same provider route${result.fallbackReason ? ` (${result.fallbackReason})` : ""}. No alternate provider was called; human confirmation is required.`,
        );
      } else {
        setAnnouncement(
          `${providerBadge(result.provider)} analysis ${result.fixture ? "simulated" : "completed"} for intake revision ${result.intakeRevision}. Human confirmation is required; no alternate provider was called.`,
        );
      }
      if (!result.fixture) await refresh();
    } catch (error) {
      const reason = error instanceof Error ? error.message : "Unknown provider error";
      setAnnouncement(
        `${providerBadge(newInvocationProvider)} request failed: ${reason}. No alternate provider was called.`,
      );
      if (loadResult.source === "api") await refresh("dispatcher");
    } finally {
      setAnalysisBusy(false);
    }
  }

  const eventHealth = loadResult?.source !== "api"
    ? loadResult?.data.health.events ?? "offline"
    : eventState.phase === "subscribed"
      ? "healthy"
      : eventState.phase === "connecting" || eventState.phase === "reconnecting"
        ? "degraded"
        : "offline";
  const eventLabel = eventState.phase === "blocked"
    ? "authentication transport unavailable"
    : eventState.phase === "subscribed"
      ? `subscribed at sequence ${eventState.lastSequence}`
      : eventState.phase;
  const sessionName = authenticatedIdentity?.displayName ?? "Demo Coordinator";
  const sessionRole = authMode === "oidc"
    ? roleGrant?.backendRole ?? "authenticated"
    : "teaching demo";

  return (
    <div className="app-shell">
      <SimulationBanner />

      <header className="app-header">
        <div className="brand-lockup">
          <span className="brand-mark" aria-hidden="true">
            LM
          </span>
          <div>
            <span className="eyebrow">Five-agent digital twin</span>
            <strong>Last Mile Mumbai</strong>
          </div>
        </div>

        <div className="header-context">
          <div>
            <span>Current workspace</span>
            <strong>{activeRole.label}</strong>
          </div>
          <div>
            <span>Mode</span>
            <strong>{authMode === "oidc" ? "OIDC authenticated simulation" : "Teaching demo headers"}</strong>
          </div>
          <div>
            <span>Next AI invocation</span>
            <strong className={newInvocationProvider === "openai" ? "remote-text" : undefined}>
              {providerBadge(newInvocationProvider)}
            </strong>
          </div>
        </div>

        <button
          type="button"
          className="user-chip"
          onClick={() => authMode === "oidc" ? void onLogout() : demoAction("Account menu opened for Demo Coordinator")}
          aria-label={authMode === "oidc" ? `Sign out ${sessionName}` : "Open account menu for Demo Coordinator"}
        >
          <span>{initials(sessionName)}</span>
          <span><strong>{sessionName}</strong><small>{authMode === "oidc" ? `${sessionRole} · sign out` : sessionRole}</small></span>
        </button>
      </header>

      <nav className="role-nav" aria-label="Role workspaces">
        {availableRoles.map((option) => (
          <button
            type="button"
            key={option.id}
            className={`role-nav__item${option.id === role ? " role-nav__item--active" : ""}`}
            onClick={() => changeRole(option.id)}
            aria-current={option.id === role ? "page" : undefined}
          >
            <span className="role-nav__icon" aria-hidden="true">{option.short}</span>
            <span><strong>{option.label}</strong><small>{option.description}</small></span>
          </button>
        ))}
      </nav>

      <div className="environment-bar">
        <div className="environment-bar__health" aria-label="Service health">
          <span><i className={`health-dot health-dot--${loadResult?.data.health.api ?? "offline"}`} />API {loadResult?.data.health.api ?? "loading"}</span>
          <span><i className={`health-dot health-dot--${eventHealth}`} />Events {eventLabel}</span>
          <span><i className={`health-dot health-dot--${loadResult?.data.health.simulation ?? "offline"}`} />Simulation {loadResult?.data.health.simulation ?? "loading"}</span>
          {loadResult ? <small>Updated {formatClock(loadResult.data.health.updatedAt)} IST</small> : null}
        </div>
        <div className="environment-bar__source">
          <StatusPill tone={loadResult?.source === "fixture" ? "warning" : "success"}>
            {loadResult?.source === "fixture" ? "Development fixtures" : loadResult ? "Live API read models" : "Connecting"}
          </StatusPill>
          <span>All resources are fictional; backend scope follows the authenticated session.</span>
        </div>
      </div>

      {loadResult?.warning ? (
        <div className="fixture-notice" role="status">
          <strong>Fixture mode:</strong> {loadResult.warning} No mutation leaves this browser scaffold.
        </div>
      ) : null}

      {authMode === "oidc" && ["AUTH_TRANSPORT_UNAVAILABLE", "TICKET_ISSUANCE_FAILED", "RECONNECT_EXHAUSTED"].includes(eventState.code ?? "") ? (
        <div className="fixture-notice" role="status">
          <strong>Live event channel unavailable:</strong> the scoped handshake ticket could not be established. REST polling remains authoritative; no bearer token or ticket was placed in a URL.
        </div>
      ) : null}

      {!canMutate ? (
        <div className="fixture-notice" role="status">
          <strong>Read-only authenticated role:</strong> mutation commands are blocked in the browser and remain enforced by the API.
        </div>
      ) : null}

      <div className="sr-only" aria-live="polite" aria-atomic="true">{announcement}</div>
      <div className="toast" role="status" aria-live="polite">
        <span aria-hidden="true">i</span>
        <p>{announcement}</p>
      </div>

      <main id="main-content" className="app-main" tabIndex={-1}>
        {loading ? (
          <div className="loading-state" role="status">
            <span className="spinner" aria-hidden="true" />
            <strong>Loading simulation workspace…</strong>
          </div>
        ) : loadError ? (
          <div className="error-state" role="alert">
            <strong>Unable to load the workspace</strong>
            <p>{loadError}</p>
            <button type="button" className="button button--primary" onClick={() => void refresh()}>Retry</button>
          </div>
        ) : loadResult ? (
          <>
            {role === "dispatcher" ? (
              <DispatcherView
                incidents={loadResult.data.incidents}
                selectedIncidentId={selectedIncidentId}
                onSelectIncident={selectIncident}
                provider={newInvocationProvider}
                providers={loadResult.data.providers}
                onProviderChange={changeProvider}
                remoteProcessingAcknowledged={remoteProcessingAcknowledged}
                onRemoteProcessingAcknowledgementChange={
                  setRemoteProcessingAcknowledged
                }
                onAnalyze={(incident) => void analyze(incident)}
                onRefresh={() => void refresh()}
                onDemoAction={demoAction}
                analysisBusy={analysisBusy}
                onCommand={(action) => void runCommand(action)}
                commandBusy={commandBusy}
                fixtureMode={loadResult.source === "fixture"}
                hospitalOffers={loadResult.data.hospitalOffers}
              />
            ) : null}
            {role === "hospital" ? (
              <HospitalView
                offers={loadResult.data.hospitalOffers}
                incidents={loadResult.data.incidents}
                onDemoAction={demoAction}
                onCommand={(action) => void runCommand(action)}
                commandBusy={commandBusy}
                fixtureMode={loadResult.source === "fixture"}
              />
            ) : null}
            {role === "driver" ? (
              <DriverView
                mission={loadResult.data.crewMission}
                onDemoAction={demoAction}
                onCommand={(action) => void runCommand(action)}
                commandBusy={commandBusy}
                fixtureMode={loadResult.source === "fixture"}
              />
            ) : null}
            {role === "research" ? (
              <ResearchView
                experiments={loadResult.data.experimentRuns}
                providers={loadResult.data.providers}
                onDemoAction={demoAction}
                onCommand={(action) => void runCommand(action)}
                commandBusy={commandBusy}
                fixtureMode={loadResult.source === "fixture"}
              />
            ) : null}
          </>
        ) : null}
      </main>

      <footer className="app-footer">
        <span>Last Mile Mumbai · academic prototype scaffold</span>
        <span>Not for emergencies · not medically validated · no real-world integrations</span>
      </footer>
    </div>
  );
}

export function App() {
  const auth = useAuth();
  if (auth.status === "initializing") {
    return <AuthGate kind="loading" onLogin={() => undefined} />;
  }
  if (auth.status === "error") {
    return <AuthGate kind="error" onLogin={() => undefined} />;
  }
  if (auth.mode === "oidc" && (auth.status !== "authenticated" || !auth.identity)) {
    return <AuthGate kind="login" onLogin={() => void auth.login()} />;
  }
  return (
    <DashboardApp
      key={`${auth.mode}:${auth.identity?.subject ?? "demo"}`}
      authMode={auth.mode}
      authenticatedIdentity={auth.identity}
      onLogout={auth.logout}
    />
  );
}
