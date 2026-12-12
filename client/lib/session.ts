import { cache } from "react";
import { headers } from "next/headers";
import { redirect } from "next/navigation";

import type { Session } from "@/lib/auth";

const API_URL = process.env.API_URL || "http://localhost:8000";

interface MeResponse {
  auth_type?: "staff" | "pengawas";
  sub?: string;
  name?: string;
  email?: string;
  roles?: string[];
  expires_at?: number;
}

/**
 * Read the FastAPI session for this request. The real authorization is
 * always the FastAPI /auth/me check; this is only the page-level projection.
 */
export const getSession = cache(async (): Promise<Session | null> => {
  const incoming = await headers();
  const cookie = incoming.get("cookie") || "";
  if (!cookie) return null;

  try {
    const response = await fetch(`${API_URL}/auth/me`, {
      headers: { cookie },
      cache: "no-store",
    });
    if (!response.ok) return null;
    const data = (await response.json()) as MeResponse;
    return {
      authType: data.auth_type === "pengawas" ? "pengawas" : "staff",
      sub: data.sub || "",
      name: data.name || "",
      email: data.email || "",
      roles: data.roles || [],
      expires_at: data.expires_at || 0,
    };
  } catch {
    return null;
  }
});

export async function requireSession(): Promise<Session> {
  const session = await getSession();
  if (!session) redirect("/login");
  return session;
}
