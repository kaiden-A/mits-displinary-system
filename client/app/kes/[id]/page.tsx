import { redirect } from "next/navigation";
import { requireSession } from "@/lib/session";
import { canAccessRoute, homePath } from "@/lib/permissions";
import CaseWorkspace from "@/components/CaseWorkspace";

export const dynamic = "force-dynamic";

export default async function CasePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const session = await requireSession();
  if (!canAccessRoute(session, "/kes")) redirect(homePath(session));
  return <CaseWorkspace id={id} roles={session.roles} authType={session.authType} name={session.name} />;
}
