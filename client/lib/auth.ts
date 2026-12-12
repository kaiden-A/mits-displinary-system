export const SESSION_COOKIE =
  process.env.NEXT_PUBLIC_SESSION_COOKIE ?? "spsm_session";
export const PW_COOKIE = "pw_session";

export interface Session {
  authType: "staff" | "pengawas";
  sub: string;
  name: string;
  email: string;
  roles: string[];
  expires_at: number;
}
