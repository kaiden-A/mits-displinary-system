import { redirect } from "next/navigation";
import { requireSession } from "@/lib/session";
import { canAccessRoute, homePath } from "@/lib/permissions";
import StudentProfile from "@/components/StudentProfile";

export const dynamic = "force-dynamic";

export default async function StudentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const session = await requireSession();
  if (!canAccessRoute(session, "/murid")) redirect(homePath(session));
  return <StudentProfile id={id} />;
}
