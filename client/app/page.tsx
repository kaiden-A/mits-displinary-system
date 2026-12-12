import { redirect } from "next/navigation";
import { getSession } from "@/lib/session";
import { homePath } from "@/lib/permissions";

export default async function Home() {
  const session = await getSession();
  if (session) {
    redirect(homePath(session));
  }
  redirect("/login");
}