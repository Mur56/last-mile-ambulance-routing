/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string;
  readonly VITE_AUTH_MODE?: "demo" | "oidc";
  readonly VITE_ENABLE_FIXTURES?: string;
  readonly VITE_DEMO_HOSPITAL_CODE?: string;
  readonly VITE_DEMO_AMBULANCE_CODE?: string;
  readonly VITE_OIDC_ISSUER?: string;
  readonly VITE_OIDC_CLIENT_ID?: string;
  readonly VITE_OIDC_API_AUDIENCE?: string;
  readonly VITE_OIDC_API_CLIENT_ID?: string;
  readonly VITE_WS_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
