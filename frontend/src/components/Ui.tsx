import type { ReactNode } from "react";
import type { RouteLeg, Urgency } from "../types";

export function formatClock(value: string | null): string {
  if (!value) return "Not started";
  const date = new Date(value);
  return new Intl.DateTimeFormat("en-IN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "Asia/Kolkata",
  }).format(date);
}

export function formatStatus(value: string): string {
  return value.replaceAll("_", " ").toLowerCase().replace(/(^|\s)\S/g, (letter) => letter.toUpperCase());
}

export function UrgencyPill({ urgency }: { urgency: Urgency }) {
  return <span className={`urgency urgency--${urgency.toLowerCase()}`}>{urgency}</span>;
}

export function StatusPill({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "success" | "warning" | "danger" | "remote" | "local";
}) {
  return <span className={`status-pill status-pill--${tone}`}>{children}</span>;
}

export function Metric({
  label,
  value,
  detail,
}: {
  label: string;
  value: ReactNode;
  detail?: string;
}) {
  return (
    <div className="metric">
      <span>{label}</span>
      <strong>{value}</strong>
      {detail ? <small>{detail}</small> : null}
    </div>
  );
}

export function SectionHeading({
  eyebrow,
  title,
  aside,
}: {
  eyebrow?: string;
  title: string;
  aside?: ReactNode;
}) {
  return (
    <div className="section-heading">
      <div>
        {eyebrow ? <span className="eyebrow">{eyebrow}</span> : null}
        <h2>{title}</h2>
      </div>
      {aside ? <div className="section-heading__aside">{aside}</div> : null}
    </div>
  );
}

export function RouteCard({ route }: { route: RouteLeg }) {
  const isActive = route.status === "active";
  return (
    <article className={`route-card${isActive ? " route-card--active" : ""}`}>
      <div className="route-card__header">
        <span className="route-card__leg">{route.leg === "TO_SCENE" ? "LEG A" : "LEG B"}</span>
        <StatusPill tone={isActive ? "success" : "neutral"}>{formatStatus(route.status)}</StatusPill>
      </div>
      <div className="route-line" aria-hidden="true">
        <span />
        <i />
        <span />
      </div>
      <div className="route-card__places">
        <span>{route.from}</span>
        <strong>{route.to}</strong>
      </div>
      <div className="route-card__metrics">
        <strong>{route.etaMinutes} min</strong>
        <span>{route.distanceKm.toFixed(1)} km</span>
        <span>{formatStatus(route.provider)}</span>
        <span>v{route.version}</span>
      </div>
    </article>
  );
}

export function EmptyState({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="empty-state">
      <span aria-hidden="true">○</span>
      <strong>{title}</strong>
      <p>{children}</p>
    </div>
  );
}
