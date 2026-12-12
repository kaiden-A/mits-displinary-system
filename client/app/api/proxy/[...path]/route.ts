import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

const API_URL = process.env.API_URL || "http://localhost:8000";

async function handle(request: NextRequest, method: string) {
  const cookie = request.headers.get("cookie") || "";
  if (!cookie) {
    return NextResponse.json({ detail: "Not authenticated." }, { status: 401 });
  }

  const path = request.nextUrl.pathname.replace(/^\/api\/proxy/, "");
  const search = request.nextUrl.searchParams.toString();

  const headers: Record<string, string> = { Cookie: cookie };
  const origin = request.headers.get("origin");
  if (origin) headers["Origin"] = origin;

  let body: string | undefined;
  if (method !== "GET" && method !== "HEAD") {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(await request.json().catch(() => ({})));
  }

  try {
    const res = await fetch(`${API_URL}${path}${search ? `?${search}` : ""}`, {
      method,
      headers,
      body,
      cache: "no-store",
    });
    const text = await res.text();
    return new NextResponse(text, {
      status: res.status,
      headers: {
        "Content-Type": res.headers.get("content-type") || "application/json",
        "Cache-Control": "no-store",
      },
    });
  } catch {
    return NextResponse.json({ detail: "API server unreachable." }, { status: 502 });
  }
}

export async function GET(request: NextRequest) {
  return handle(request, "GET");
}
export async function POST(request: NextRequest) {
  return handle(request, "POST");
}
export async function PATCH(request: NextRequest) {
  return handle(request, "PATCH");
}
export async function PUT(request: NextRequest) {
  return handle(request, "PUT");
}
export async function DELETE(request: NextRequest) {
  return handle(request, "DELETE");
}
