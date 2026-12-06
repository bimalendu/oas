import { useAuthStore } from "./authStore";

export const IDENTITY_API = "/api/identity/v1";

export type RoleCode = "admin" | "author" | "reviewer" | "candidate";

export interface Me {
  id: string;
  email: string;
  full_name: string;
  roles: RoleCode[];
  tenant: { id: string; slug: string; name: string };
}

interface TokenResponse {
  access_token: string;
  expires_in: number;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | undefined,
  ) {
    super(`API error ${String(status)}${code ? ` (${code})` : ""}`);
  }
}

async function toError(response: Response): Promise<ApiError> {
  let code: string | undefined;
  try {
    const body = (await response.json()) as { code?: string };
    code = body.code;
  } catch {
    code = undefined;
  }
  return new ApiError(response.status, code);
}

function readCookie(name: string): string | null {
  const prefix = `${name}=`;
  for (const part of document.cookie.split("; ")) {
    if (part.startsWith(prefix)) return decodeURIComponent(part.slice(prefix.length));
  }
  return null;
}

function csrfHeaders(): HeadersInit {
  return { "X-CSRF-Token": readCookie("oas_csrf") ?? "" };
}

async function doRefresh(): Promise<string | null> {
  if (readCookie("oas_csrf") === null) return null;
  const response = await fetch(`${IDENTITY_API}/auth/refresh`, {
    method: "POST",
    headers: csrfHeaders(),
    credentials: "same-origin",
  });
  const token = response.ok ? ((await response.json()) as TokenResponse).access_token : null;
  useAuthStore.getState().setAccessToken(token);
  return token;
}

let inFlight: Promise<string | null> | null = null;

/**
 * Exchange the refresh cookie for a new access token. Refresh tokens rotate, and presenting
 * an old one signs the user out everywhere, so refreshes are serialised: within this tab by
 * sharing one promise, and across tabs with a Web Lock.
 */
export function refreshSession(): Promise<string | null> {
  inFlight ??= (
    "locks" in navigator ? navigator.locks.request("oas-session-refresh", doRefresh) : doRefresh()
  ).finally(() => {
    inFlight = null;
  });
  return inFlight;
}

/** Call the identity API with the access token, refreshing it once on a 401. */
export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const send = (token: string | null) => {
    const headers = new Headers(init.headers);
    headers.set("Accept", "application/json");
    if (init.body) headers.set("Content-Type", "application/json");
    if (token) headers.set("Authorization", `Bearer ${token}`);
    return fetch(`${IDENTITY_API}${path}`, { ...init, headers, credentials: "same-origin" });
  };

  let response = await send(useAuthStore.getState().accessToken);
  if (response.status === 401) {
    const token = await refreshSession();
    if (token) response = await send(token);
  }
  if (!response.ok) throw await toError(response);
  return (await response.json()) as T;
}

export async function login(tenant: string, email: string, password: string): Promise<void> {
  const response = await fetch(`${IDENTITY_API}/auth/login`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ tenant, email, password }),
  });
  if (!response.ok) throw await toError(response);
  const body = (await response.json()) as TokenResponse;
  useAuthStore.getState().setAccessToken(body.access_token);
}

export async function logout(): Promise<void> {
  try {
    await fetch(`${IDENTITY_API}/auth/logout`, {
      method: "POST",
      headers: csrfHeaders(),
      credentials: "same-origin",
    });
  } finally {
    useAuthStore.getState().setAccessToken(null);
  }
}
