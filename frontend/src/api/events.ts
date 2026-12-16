import type { AuthMode } from "../auth/types";
import type { RawEvent } from "./contracts";
import { ApiRequestError, requestJson } from "./http";

export type EventStreamPhase =
  | "idle"
  | "connecting"
  | "subscribed"
  | "reconnecting"
  | "blocked"
  | "stopped";

export interface EventStreamState {
  phase: EventStreamPhase;
  code: string | null;
  lastSequence: number;
  reconnectAttempt: number;
}

export type AuthoritativeRefreshReason = "event" | "sequence_gap";

export interface BrowserWebSocket {
  readonly protocol?: string;
  onopen: ((event: Event) => void) | null;
  onmessage: ((event: MessageEvent) => void) | null;
  onclose: ((event: CloseEvent) => void) | null;
  onerror: ((event: Event) => void) | null;
  send(data: string): void;
  close(code?: number, reason?: string): void;
}

export type WebSocketFactory = (url: string, protocols?: readonly string[]) => BrowserWebSocket;
export type EventStreamTicketProvider = (
  incidentId: string,
  afterSequence: number,
) => Promise<string>;

type ParsedServerMessage =
  | { type: "subscribed"; incidentId: string; afterSequence: number }
  | { type: "heartbeat" }
  | { type: "event"; event: RawEvent }
  | { type: "error"; code: string };

export interface ScopedEventStreamOptions {
  authMode: AuthMode;
  incidentId: string;
  afterSequence?: number;
  webSocketUrl: string;
  onState(state: EventStreamState): void;
  onAuthoritativeRefresh(reason: AuthoritativeRefreshReason, event?: RawEvent): void | Promise<void>;
  webSocketFactory?: WebSocketFactory;
  ticketProvider?: EventStreamTicketProvider;
  random?: () => number;
  setTimer?: typeof window.setTimeout;
  clearTimer?: typeof window.clearTimeout;
}

const MAX_RECONNECT_ATTEMPTS = 8;
const MAX_DEDUPLICATION_IDS = 512;
const MAX_MESSAGE_CHARACTERS = 64_000;
const TICKET_PROTOCOL_PREFIX = "last-mile.events.v1.ticket.";

function objectRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function boundedString(value: unknown, maxLength = 512): value is string {
  return typeof value === "string" && value.length > 0 && value.length <= maxLength;
}

function safeSequence(value: unknown, minimum = 0): value is number {
  return Number.isSafeInteger(value) && typeof value === "number" && value >= minimum;
}

function validatedEvent(value: unknown, incidentId: string): RawEvent | null {
  const event = objectRecord(value);
  if (!event || event.incident_id !== incidentId) return null;
  const stringFields = [
    "event_id",
    "event_type",
    "aggregate_type",
    "aggregate_id",
    "correlation_id",
    "actor",
    "occurred_at",
  ] as const;
  if (stringFields.some((field) => !boundedString(event[field]))) return null;
  if (!safeSequence(event.schema_version, 1) || !safeSequence(event.aggregate_sequence, 1)) {
    return null;
  }
  if (!safeSequence(event.incident_sequence, 1) || !objectRecord(event.payload)) return null;
  if (event.causation_id !== null && !boundedString(event.causation_id)) {
    return null;
  }
  if (Number.isNaN(Date.parse(String(event.occurred_at)))) return null;
  return event as unknown as RawEvent;
}

export function parseEventStreamMessage(raw: unknown, incidentId: string): ParsedServerMessage | null {
  if (typeof raw !== "string" || raw.length > MAX_MESSAGE_CHARACTERS) return null;
  let decoded: unknown;
  try {
    decoded = JSON.parse(raw);
  } catch {
    return null;
  }
  const message = objectRecord(decoded);
  if (!message || !boundedString(message.type, 32)) return null;
  if (message.type === "subscribed") {
    if (message.incident_id !== incidentId || !safeSequence(message.after_sequence)) return null;
    if (!boundedString(message.stream_cursor)) return null;
    return { type: "subscribed", incidentId, afterSequence: message.after_sequence };
  }
  if (message.type === "heartbeat") {
    return boundedString(message.stream_cursor) ? { type: "heartbeat" } : null;
  }
  if (message.type === "event") {
    if (!boundedString(message.stream_cursor)) return null;
    const event = validatedEvent(message.event, incidentId);
    return event ? { type: "event", event } : null;
  }
  if (message.type === "error") {
    return /^[A-Z][A-Z0-9_]{0,63}$/.test(String(message.code))
      ? { type: "error", code: String(message.code) }
      : null;
  }
  return null;
}

function defaultSocketFactory(url: string, protocols?: readonly string[]): BrowserWebSocket {
  return new WebSocket(url, protocols ? [...protocols] : undefined);
}

interface EventStreamTicketResponse {
  websocket_subprotocol: string;
  incident_id: string;
  after_sequence: number;
  expires_at: string;
}

function validTicketProtocol(value: unknown): value is string {
  if (typeof value !== "string" || !value.startsWith(TICKET_PROTOCOL_PREFIX)) return false;
  const opaque = value.slice(TICKET_PROTOCOL_PREFIX.length);
  return opaque.length >= 32 && opaque.length <= 128 && /^[A-Za-z0-9_-]+$/.test(opaque);
}

export async function requestEventStreamTicket(
  incidentId: string,
  afterSequence: number,
): Promise<string> {
  const response = await requestJson<EventStreamTicketResponse>("/event-stream-tickets", {
    method: "POST",
    cache: "no-store",
    headers: { "Cache-Control": "no-store" },
    body: JSON.stringify({ incident_id: incidentId, after_sequence: afterSequence }),
  });
  const expiry = Date.parse(response.expires_at);
  if (
    response.incident_id !== incidentId
    || response.after_sequence !== afterSequence
    || !validTicketProtocol(response.websocket_subprotocol)
    || !Number.isFinite(expiry)
    || expiry <= Date.now()
    || expiry > Date.now() + 35_000
  ) {
    throw new Error("EVENT_STREAM_TICKET_RESPONSE_INVALID");
  }
  return response.websocket_subprotocol;
}

export function eventWebSocketUrl(
  configuredUrl = import.meta.env.VITE_WS_URL,
  apiBase = import.meta.env.VITE_API_BASE_URL ?? "/api/v1",
  location = window.location,
): string {
  if (configuredUrl) {
    const explicit = new URL(configuredUrl);
    if (!["ws:", "wss:"].includes(explicit.protocol) || explicit.username || explicit.password) {
      throw new Error("VITE_WS_URL_INVALID");
    }
    explicit.search = "";
    explicit.hash = "";
    const api = new URL(apiBase, location.origin);
    const expectedProtocol = api.protocol === "https:" ? "wss:" : "ws:";
    if (explicit.protocol !== expectedProtocol || explicit.host !== api.host) {
      throw new Error("VITE_WS_URL_OUTSIDE_API_ORIGIN");
    }
    return explicit.toString();
  }
  const api = new URL(apiBase, location.origin);
  api.protocol = api.protocol === "https:" ? "wss:" : "ws:";
  api.pathname = "/ws/v1/events";
  api.search = "";
  api.hash = "";
  return api.toString();
}

export class ScopedIncidentEventStream {
  private readonly factory: WebSocketFactory;
  private readonly random: () => number;
  private readonly setTimer: typeof window.setTimeout;
  private readonly clearTimer: typeof window.clearTimeout;
  private readonly ticketProvider: EventStreamTicketProvider | null;
  private socket: BrowserWebSocket | null = null;
  private reconnectTimer: number | null = null;
  private refreshTimer: number | null = null;
  private active = false;
  private subscribed = false;
  private sequence: number;
  private reconnectAttempt = 0;
  private connectionGeneration = 0;
  private readonly seenIds = new Set<string>();
  private readonly seenOrder: string[] = [];

  constructor(private readonly options: ScopedEventStreamOptions) {
    this.factory = options.webSocketFactory ?? defaultSocketFactory;
    this.random = options.random ?? Math.random;
    this.setTimer = options.setTimer ?? globalThis.setTimeout.bind(globalThis);
    this.clearTimer = options.clearTimer ?? globalThis.clearTimeout.bind(globalThis);
    this.ticketProvider = options.ticketProvider
      ?? (options.authMode === "oidc" ? requestEventStreamTicket : null);
    this.sequence = options.afterSequence ?? 0;
  }

  start(): void {
    if (this.active) return;
    this.active = true;
    void this.connect();
  }

  stop(): void {
    this.active = false;
    this.connectionGeneration += 1;
    this.subscribed = false;
    if (this.reconnectTimer !== null) this.clearTimer(this.reconnectTimer);
    if (this.refreshTimer !== null) this.clearTimer(this.refreshTimer);
    this.reconnectTimer = null;
    this.refreshTimer = null;
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      socket.onclose = null;
      socket.close(1000, "client stop");
    }
    this.emit("stopped", null);
  }

  private async connect(): Promise<void> {
    if (!this.active) return;
    const generation = ++this.connectionGeneration;
    this.emit(this.reconnectAttempt ? "reconnecting" : "connecting", null);
    let protocol: string | null = null;
    if (this.options.authMode === "oidc") {
      if (!this.ticketProvider) {
        this.active = false;
        this.emit("blocked", "AUTH_TRANSPORT_UNAVAILABLE");
        return;
      }
      try {
        protocol = await this.ticketProvider(this.options.incidentId, this.sequence);
      } catch (error) {
        if (!this.active || generation !== this.connectionGeneration) return;
        if (error instanceof ApiRequestError && [401, 403].includes(error.status)) {
          this.active = false;
          this.emit("stopped", error.status === 401 ? "SESSION_REJECTED" : "SCOPE_REJECTED");
          return;
        }
        this.scheduleReconnect("TICKET_ISSUANCE_FAILED");
        return;
      }
      if (!validTicketProtocol(protocol)) {
        this.failClosed("EVENT_STREAM_TICKET_INVALID");
        return;
      }
    }
    if (!this.active || generation !== this.connectionGeneration) return;
    let socket: BrowserWebSocket;
    try {
      socket = this.factory(
        this.options.webSocketUrl,
        protocol === null ? undefined : [protocol],
      );
    } catch {
      this.scheduleReconnect("SOCKET_CONSTRUCTION_FAILED");
      return;
    }
    this.socket = socket;
    socket.onopen = () => {
      if (!this.active || socket !== this.socket) return;
      if (protocol !== null && socket.protocol !== protocol) {
        this.failClosed("WEBSOCKET_SUBPROTOCOL_MISMATCH");
        return;
      }
      socket.send(JSON.stringify({
        type: "subscribe",
        incident_id: this.options.incidentId,
        after_sequence: this.sequence,
      }));
    };
    socket.onmessage = (event) => {
      if (!this.active || socket !== this.socket) return;
      this.receive(event.data);
    };
    socket.onerror = () => {
      if (socket === this.socket) socket.close(1011, "transport error");
    };
    socket.onclose = (event) => {
      if (socket !== this.socket) return;
      this.socket = null;
      this.subscribed = false;
      if (!this.active) return;
      if ([1008, 4401, 4403].includes(event.code)) {
        this.active = false;
        this.emit("stopped", event.code === 4401 ? "SESSION_REJECTED" : "SCOPE_REJECTED");
        return;
      }
      this.scheduleReconnect("CONNECTION_CLOSED");
    };
  }

  private receive(raw: unknown): void {
    const message = parseEventStreamMessage(raw, this.options.incidentId);
    if (!message) {
      this.failClosed("INVALID_EVENT_MESSAGE");
      return;
    }
    if (message.type === "error") {
      this.failClosed(message.code);
      return;
    }
    if (message.type === "subscribed") {
      if (message.afterSequence !== this.sequence) {
        this.failClosed("SUBSCRIPTION_SEQUENCE_MISMATCH");
        return;
      }
      this.subscribed = true;
      this.emit("subscribed", null);
      return;
    }
    if (!this.subscribed) {
      this.failClosed("EVENT_BEFORE_SUBSCRIPTION");
      return;
    }
    if (message.type === "heartbeat") {
      this.reconnectAttempt = 0;
      return;
    }
    const event = message.event;
    if (this.seenIds.has(event.event_id) || event.incident_sequence <= this.sequence) return;
    if (event.incident_sequence !== this.sequence + 1) {
      void this.options.onAuthoritativeRefresh("sequence_gap");
      this.restartAfterGap();
      return;
    }
    this.sequence = event.incident_sequence;
    this.reconnectAttempt = 0;
    this.remember(event.event_id);
    this.emit("subscribed", null);
    if (this.refreshTimer === null) {
      this.refreshTimer = this.setTimer(() => {
        this.refreshTimer = null;
        void this.options.onAuthoritativeRefresh("event", event);
      }, 150);
    }
  }

  private remember(eventId: string): void {
    this.seenIds.add(eventId);
    this.seenOrder.push(eventId);
    if (this.seenOrder.length > MAX_DEDUPLICATION_IDS) {
      const oldest = this.seenOrder.shift();
      if (oldest) this.seenIds.delete(oldest);
    }
  }

  private restartAfterGap(): void {
    const socket = this.socket;
    this.socket = null;
    this.subscribed = false;
    if (socket) {
      socket.onclose = null;
      socket.close(1000, "sequence gap");
    }
    this.scheduleReconnect("SEQUENCE_GAP");
  }

  private failClosed(code: string): void {
    this.active = false;
    this.subscribed = false;
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      socket.onclose = null;
      socket.close(1008, code.slice(0, 80));
    }
    this.emit("stopped", code);
  }

  private scheduleReconnect(code: string): void {
    if (!this.active) return;
    if (this.reconnectAttempt >= MAX_RECONNECT_ATTEMPTS) {
      this.active = false;
      this.emit("stopped", "RECONNECT_EXHAUSTED");
      return;
    }
    const attempt = this.reconnectAttempt++;
    const ceiling = Math.min(15_000, 500 * 2 ** attempt);
    const delay = Math.round(ceiling * (0.5 + this.random() * 0.5));
    this.emit("reconnecting", code);
    this.reconnectTimer = this.setTimer(() => {
      this.reconnectTimer = null;
      void this.connect();
    }, delay);
  }

  private emit(phase: EventStreamPhase, code: string | null): void {
    this.options.onState({
      phase,
      code,
      lastSequence: this.sequence,
      reconnectAttempt: this.reconnectAttempt,
    });
  }
}
