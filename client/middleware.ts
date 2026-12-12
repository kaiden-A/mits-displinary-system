import { NextResponse, type NextRequest } from "next/server";
import { PW_COOKIE, SESSION_COOKIE } from "@/lib/auth";

// UX only. The real authorization is always the FastAPI session check.
const PUBLIC_PATHS = ["/login", "/login-pengawas", "/login-dev"];
const OPEN_PREFIXES = ["/api/", "/_next", "/favicon.ico"];

function nextWithPath(request: NextRequest) {
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-pathname", request.nextUrl.pathname);
  return NextResponse.next({ request: { headers: requestHeaders } });
}

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const hasStaff = Boolean(request.cookies.get(SESSION_COOKIE)?.value);
  const hasPengawas = Boolean(request.cookies.get(PW_COOKIE)?.value);

  if (PUBLIC_PATHS.includes(pathname)) {
    return nextWithPath(request);
  }

  if (pathname === "/" || OPEN_PREFIXES.some((prefix) => pathname.startsWith(prefix))) {
    return nextWithPath(request);
  }

  if (!hasStaff && !hasPengawas) {
    const target = pathname === "/kad" ? "/login-pengawas" : "/login";
    return NextResponse.redirect(new URL(target, request.url));
  }

  return nextWithPath(request);
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
