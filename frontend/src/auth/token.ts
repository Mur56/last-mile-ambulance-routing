export interface AccessTokenTransport {
  getAccessToken(): Promise<string>;
  sessionRejected(): void;
}

let transport: AccessTokenTransport | null = null;

export function setAccessTokenTransport(next: AccessTokenTransport | null): void {
  transport = next;
}

export async function attachBearerToken(headers: Headers): Promise<void> {
  if (!transport) return;
  const token = await transport.getAccessToken();
  if (!token || /\s/.test(token)) {
    throw new Error("OIDC_ACCESS_TOKEN_INVALID");
  }
  headers.set("Authorization", `Bearer ${token}`);
}

export function notifySessionRejected(): void {
  transport?.sessionRejected();
}
