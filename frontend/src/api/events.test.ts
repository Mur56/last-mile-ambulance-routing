import { afterEach, describe, expect, it, vi } from "vitest";
import type { RawEvent } from "./contracts";
import {
  eventWebSocketUrl,
  requestEventStreamTicket,
  ScopedIncidentEventStream,
  type BrowserWebSocket,
  type EventStreamState,
} from "./events";

const incidentId = "11111111-1111-4111-8111-111111111111";

class FakeSocket implements BrowserWebSocket {
  protocol = "";
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  sent: string[] = [];
  closeCalls: Array<{ code?: number; reason?: string }> = [];

  send(data: string): void {
    this.sent.push(data);
  }

  close(code?: number, reason?: string): void {
    this.closeCalls.push({ code, reason });
  }

  open(): void {
    this.onopen?.({} as Event);
  }

  message(value: unknown): void {
    this.onmessage?.({ data: JSON.stringify(value) } as MessageEvent);
  }

  serverClose(code: number): void {
    this.onclose?.({ code } as CloseEvent);
  }
}

function rawEvent(sequence: number, eventId = `event-${sequence}`): RawEvent {
  return {
    event_id: eventId,
    event_type: "incident.updated",
    schema_version: 1,
    aggregate_type: "incident",
    aggregate_id: incidentId,
    aggregate_sequence: sequence,
    incident_id: incidentId,
    incident_sequence: sequence,
    payload: { safe_reference: "synthetic-only" },
    correlation_id: `correlation-${sequence}`,
    causation_id: null,
    actor: "test-dispatcher",
    occurred_at: "2026-08-02T00:00:00.000Z",
  };
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("scoped incident event client", () => {
  it("mints a no-store ticket over REST without placing it in the URL", async () => {
    const ticket = `last-mile.events.v1.ticket.${"z".repeat(43)}`;
    const fetchDouble = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => new Response(JSON.stringify({
      websocket_subprotocol: ticket,
      incident_id: incidentId,
      after_sequence: 4,
      expires_at: new Date(Date.now() + 30_000).toISOString(),
    }), {
      status: 201,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    }));
    vi.stubGlobal("fetch", fetchDouble);

    await expect(requestEventStreamTicket(incidentId, 4)).resolves.toBe(ticket);
    const [url, init] = fetchDouble.mock.calls[0]!;
    expect(String(url)).not.toContain(ticket);
    expect(init?.cache).toBe("no-store");
    expect(new Headers(init?.headers).get("Cache-Control")).toBe("no-store");
  });

  it("subscribes to one incident, validates events, deduplicates, and refreshes authoritative reads", () => {
    vi.useFakeTimers();
    const socket = new FakeSocket();
    const refresh = vi.fn();
    const states: EventStreamState[] = [];
    const stream = new ScopedIncidentEventStream({
      authMode: "demo",
      incidentId,
      webSocketUrl: "ws://localhost:8000/ws/v1/events",
      webSocketFactory: () => socket,
      onState: (state) => states.push(state),
      onAuthoritativeRefresh: refresh,
    });

    stream.start();
    socket.open();
    expect(JSON.parse(socket.sent[0]!)).toEqual({
      type: "subscribe",
      incident_id: incidentId,
      after_sequence: 0,
    });
    socket.message({
      type: "subscribed",
      incident_id: incidentId,
      after_sequence: 0,
      stream_cursor: `demo:${incidentId}:0`,
    });
    socket.message({ type: "event", stream_cursor: "cursor-1", event: rawEvent(1) });
    socket.message({ type: "event", stream_cursor: "cursor-1", event: rawEvent(1) });
    vi.advanceTimersByTime(150);

    expect(refresh).toHaveBeenCalledTimes(1);
    expect(refresh).toHaveBeenCalledWith("event", expect.objectContaining({ incident_sequence: 1 }));
    expect(states.at(-1)).toMatchObject({ phase: "subscribed", lastSequence: 1 });
    stream.stop();
  });

  it("detects a sequence gap, refreshes, and reconnects with exponential jitter", () => {
    vi.useFakeTimers();
    const sockets: FakeSocket[] = [];
    const refresh = vi.fn();
    const stream = new ScopedIncidentEventStream({
      authMode: "demo",
      incidentId,
      webSocketUrl: "ws://localhost:8000/ws/v1/events",
      random: () => 0,
      webSocketFactory: () => {
        const socket = new FakeSocket();
        sockets.push(socket);
        return socket;
      },
      onState: vi.fn(),
      onAuthoritativeRefresh: refresh,
    });
    stream.start();
    sockets[0]!.open();
    sockets[0]!.message({
      type: "subscribed",
      incident_id: incidentId,
      after_sequence: 0,
      stream_cursor: "cursor-0",
    });
    sockets[0]!.message({ type: "event", stream_cursor: "cursor-2", event: rawEvent(2) });
    expect(refresh).toHaveBeenCalledWith("sequence_gap");
    expect(sockets).toHaveLength(1);
    vi.advanceTimersByTime(249);
    expect(sockets).toHaveLength(1);
    vi.advanceTimersByTime(1);
    expect(sockets).toHaveLength(2);
    stream.stop();
  });

  it("uses bounded reconnect backoff after a transient transport close", () => {
    vi.useFakeTimers();
    const sockets: FakeSocket[] = [];
    const stream = new ScopedIncidentEventStream({
      authMode: "demo",
      incidentId,
      webSocketUrl: "ws://localhost:8000/ws/v1/events",
      random: () => 1,
      webSocketFactory: () => {
        const socket = new FakeSocket();
        sockets.push(socket);
        return socket;
      },
      onState: vi.fn(),
      onAuthoritativeRefresh: vi.fn(),
    });
    stream.start();
    sockets[0]!.serverClose(1011);
    vi.advanceTimersByTime(499);
    expect(sockets).toHaveLength(1);
    vi.advanceTimersByTime(1);
    expect(sockets).toHaveLength(2);
    stream.stop();
  });

  it("mints an OIDC ticket and presents it only as the WebSocket subprotocol", async () => {
    const ticket = `last-mile.events.v1.ticket.${"a".repeat(43)}`;
    const socket = new FakeSocket();
    const factory = vi.fn((url: string, protocols?: readonly string[]) => {
      socket.protocol = protocols?.[0] ?? "";
      return socket;
    });
    const ticketProvider = vi.fn(async () => ticket);
    const onState = vi.fn();
    const stream = new ScopedIncidentEventStream({
      authMode: "oidc",
      incidentId,
      webSocketUrl: "ws://localhost:8000/ws/v1/events",
      webSocketFactory: factory,
      ticketProvider,
      onState,
      onAuthoritativeRefresh: vi.fn(),
    });
    stream.start();
    await vi.waitFor(() => expect(factory).toHaveBeenCalledTimes(1));
    expect(ticketProvider).toHaveBeenCalledWith(incidentId, 0);
    expect(factory).toHaveBeenCalledWith(
      "ws://localhost:8000/ws/v1/events",
      [ticket],
    );
    expect(factory.mock.calls[0]![0]).not.toContain(ticket);
    socket.open();
    expect(JSON.parse(socket.sent[0]!)).toEqual({
      type: "subscribe",
      incident_id: incidentId,
      after_sequence: 0,
    });
    stream.stop();
  });

  it("rejects a configured WebSocket authority outside the API origin", () => {
    expect(() => eventWebSocketUrl(
      "wss://events.example.test/ws/v1/events",
      "https://api.example.test/api/v1",
      { origin: "https://app.example.test" } as Location,
    )).toThrow("VITE_WS_URL_OUTSIDE_API_ORIGIN");
  });

  it("mints a fresh single-use ticket for every OIDC reconnect", async () => {
    vi.useFakeTimers();
    const tickets = [
      `last-mile.events.v1.ticket.${"a".repeat(43)}`,
      `last-mile.events.v1.ticket.${"b".repeat(43)}`,
    ];
    const ticketProvider = vi.fn(async () => tickets.shift()!);
    const sockets: FakeSocket[] = [];
    const protocols: string[] = [];
    const stream = new ScopedIncidentEventStream({
      authMode: "oidc",
      incidentId,
      webSocketUrl: "ws://localhost:8000/ws/v1/events",
      random: () => 0,
      ticketProvider,
      webSocketFactory: (_url, offered) => {
        const socket = new FakeSocket();
        socket.protocol = offered?.[0] ?? "";
        protocols.push(socket.protocol);
        sockets.push(socket);
        return socket;
      },
      onState: vi.fn(),
      onAuthoritativeRefresh: vi.fn(),
    });

    stream.start();
    await vi.advanceTimersByTimeAsync(0);
    sockets[0]!.serverClose(1011);
    await vi.advanceTimersByTimeAsync(250);

    expect(ticketProvider).toHaveBeenCalledTimes(2);
    expect(protocols).toHaveLength(2);
    expect(protocols[0]).not.toBe(protocols[1]);
    stream.stop();
  });

  it("closes without reducing an event for a different incident", () => {
    const socket = new FakeSocket();
    const refresh = vi.fn();
    const onState = vi.fn();
    const stream = new ScopedIncidentEventStream({
      authMode: "demo",
      incidentId,
      webSocketUrl: "ws://localhost:8000/ws/v1/events",
      webSocketFactory: () => socket,
      onState,
      onAuthoritativeRefresh: refresh,
    });
    stream.start();
    socket.open();
    socket.message({
      type: "subscribed",
      incident_id: incidentId,
      after_sequence: 0,
      stream_cursor: "cursor-0",
    });
    socket.message({
      type: "event",
      stream_cursor: "cursor-1",
      event: { ...rawEvent(1), incident_id: "different-incident" },
    });
    expect(refresh).not.toHaveBeenCalled();
    expect(socket.closeCalls.at(-1)).toMatchObject({ code: 1008 });
    expect(onState).toHaveBeenLastCalledWith(expect.objectContaining({
      phase: "stopped",
      code: "INVALID_EVENT_MESSAGE",
    }));
  });
});
