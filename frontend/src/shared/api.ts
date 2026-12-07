import { useAuthStore } from "./authStore";

export const IDENTITY_API = "/api/identity/v1";
export const CONTENT_API = "/api/content/v1";
export const EXAM_API = "/api/exam/v1";
export const RESULTS_API = "/api/results/v1";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | undefined,
    readonly detail: string | undefined,
  ) {
    super(detail ?? `API error ${String(status)}${code ? ` (${code})` : ""}`);
  }
}

/** True when the request never got an answer (offline, connection refused, timed out). */
export function isNetworkError(error: unknown): boolean {
  return (
    error instanceof TypeError ||
    (error instanceof DOMException &&
      (error.name === "TimeoutError" || error.name === "AbortError"))
  );
}

async function toError(response: Response): Promise<ApiError> {
  try {
    const body = (await response.json()) as { code?: string; detail?: unknown };
    const detail = typeof body.detail === "string" ? body.detail : undefined;
    return new ApiError(response.status, body.code, detail);
  } catch {
    return new ApiError(response.status, undefined, undefined);
  }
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

interface TokenResponse {
  access_token: string;
  expires_in: number;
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
 * sharing one promise, and across tabs with a Web Lock. Rejects when offline.
 */
export function refreshSession(): Promise<string | null> {
  inFlight ??= (
    "locks" in navigator ? navigator.locks.request("oas-session-refresh", doRefresh) : doRefresh()
  ).finally(() => {
    inFlight = null;
  });
  return inFlight;
}

export interface FetchOptions {
  method?: string;
  /** Sent as JSON, unless it is a Blob (sent raw with its own type). */
  body?: unknown;
  signal?: AbortSignal;
}

/** Send the request with the access token, refreshing it once on a 401. */
export async function apiResponse(path: string, options: FetchOptions = {}): Promise<Response> {
  const send = (token: string | null) => {
    const headers = new Headers({ Accept: "application/json" });
    let body: BodyInit | undefined;
    if (options.body instanceof Blob) {
      body = options.body;
      headers.set("Content-Type", options.body.type || "application/octet-stream");
    } else if (options.body !== undefined) {
      body = JSON.stringify(options.body);
      headers.set("Content-Type", "application/json");
    }
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const init: RequestInit = {
      method: options.method ?? "GET",
      headers,
      credentials: "same-origin",
    };
    if (body !== undefined) init.body = body;
    if (options.signal) init.signal = options.signal;
    return fetch(path, init);
  };

  let response = await send(useAuthStore.getState().accessToken);
  if (response.status === 401) {
    const token = await refreshSession();
    if (token) response = await send(token);
  }
  if (!response.ok) throw await toError(response);
  return response;
}

/** Call an API and parse its JSON (undefined for 204 No Content). */
export async function apiFetch<T>(path: string, options: FetchOptions = {}): Promise<T> {
  const response = await apiResponse(path, options);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export function query(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export async function login(tenant: string, loginId: string, password: string): Promise<void> {
  const response = await fetch(`${IDENTITY_API}/auth/login`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ tenant, login: loginId, password }),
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
