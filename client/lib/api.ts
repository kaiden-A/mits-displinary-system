import { headers } from "next/headers";

const API_URL = process.env.API_URL || "http://localhost:8000";

export interface ApiError {
  detail?: string;
}

/**
 * Call FastAPI from a server component with the caller's session cookie.
 * FastAPI resolves the session and enforces every role/ownership check.
 */
export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const incoming = await headers();
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    signal: init?.signal || AbortSignal.timeout(10_000),
    headers: {
      "Content-Type": "application/json",
      cookie: incoming.get("cookie") || "",
      ...(init?.headers || {}),
    },
    cache: "no-store",
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as ApiError;
      detail = body.detail || detail;
    } catch {
      /* ignore */
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}
