import { useEffect, useRef, useState } from "react";
import type { AuthMode } from "../auth/types";
import {
  eventWebSocketUrl,
  ScopedIncidentEventStream,
  type AuthoritativeRefreshReason,
  type EventStreamState,
} from "../api/events";

const IDLE_STATE: EventStreamState = {
  phase: "idle",
  code: null,
  lastSequence: 0,
  reconnectAttempt: 0,
};

export function useIncidentEvents({
  authMode,
  enabled,
  incidentId,
  onAuthoritativeRefresh,
}: {
  authMode: AuthMode;
  enabled: boolean;
  incidentId: string | null;
  onAuthoritativeRefresh(reason: AuthoritativeRefreshReason): void | Promise<void>;
}): EventStreamState {
  const [state, setState] = useState(IDLE_STATE);
  const refreshRef = useRef(onAuthoritativeRefresh);
  refreshRef.current = onAuthoritativeRefresh;

  useEffect(() => {
    if (!enabled || !incidentId) {
      setState(IDLE_STATE);
      return;
    }
    let url: string;
    try {
      url = eventWebSocketUrl();
    } catch {
      setState({ ...IDLE_STATE, phase: "stopped", code: "WEBSOCKET_CONFIGURATION_INVALID" });
      return;
    }
    const stream = new ScopedIncidentEventStream({
      authMode,
      incidentId,
      webSocketUrl: url,
      onState: setState,
      onAuthoritativeRefresh: (reason) => refreshRef.current(reason),
    });
    stream.start();
    return () => stream.stop();
  }, [authMode, enabled, incidentId]);

  return state;
}
