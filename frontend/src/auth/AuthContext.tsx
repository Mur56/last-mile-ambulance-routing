import { createContext, type ReactNode, useContext, useEffect, useMemo, useSyncExternalStore } from "react";
import { readAuthConfig } from "./config";
import {
  BrowserAuthSessionManager,
  FailedAuthSessionManager,
  type AuthSessionManager,
} from "./session";
import type { AuthSnapshot } from "./types";

interface AuthContextValue extends AuthSnapshot {
  login(): Promise<void>;
  logout(): Promise<void>;
}

function createDefaultManager(): AuthSessionManager {
  try {
    return new BrowserAuthSessionManager(readAuthConfig());
  } catch {
    return new FailedAuthSessionManager();
  }
}

const defaultManager = createDefaultManager();
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({
  children,
  manager = defaultManager,
}: {
  children: ReactNode;
  manager?: AuthSessionManager;
}) {
  const snapshot = useSyncExternalStore(manager.subscribe, manager.getSnapshot, manager.getSnapshot);
  useEffect(() => {
    void manager.start();
  }, [manager]);
  const value = useMemo<AuthContextValue>(
    () => ({
      ...snapshot,
      login: () => manager.login(),
      logout: () => manager.logout(),
    }),
    [manager, snapshot],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}
