import type { Metadata } from "next";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import "./globals.css";
import { getSession } from "@/lib/session";
import AppShell from "@/components/AppShell";

export const metadata: Metadata = {
  title: "SPSM · MITS — Sistem Pembangunan Sahsiah Murid",
};

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const requestHeaders = await headers();
  const pathname = requestHeaders.get("x-pathname") || "";
  const session = await getSession();

  // A stale cookie passes the middleware's presence check but fails the
  // FastAPI session lookup. Do not render a protected shell in that case.
  const publicPath =
    !pathname || pathname === "/" || pathname.startsWith("/login");
  if (!session && !publicPath) {
    redirect(pathname === "/kad" ? "/login-pengawas" : "/login");
  }

  return (
    <html lang="ms">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
      </head>
      <body>
        {session ? <AppShell session={session}>{children}</AppShell> : <main id="main-content" className="min-h-dvh">{children}</main>}
      </body>
    </html>
  );
}
