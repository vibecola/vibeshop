import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { ProjectClient } from "@/components/expert-procurement/ProjectClient";
import { LockedScreen } from "@/components/expert-procurement/ui";
import { requireSpecialistUser } from "@/lib/session";

export const metadata: Metadata = {
  title: "Проект комплектации — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertProcurementProjectPage({
  params,
}: {
  params: Promise<{ projectId: string }>;
}) {
  const { projectId } = await params;
  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    `/expert/procurement/${projectId}`,
  );
  if (!/^[1-9]\d{0,9}$/.test(projectId)) notFound();

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/procurement"
      emailStatus={emailStatus}
      offline={offline}
    >
      {specialist?.is_verified === false ? (
        <LockedScreen />
      ) : (
        <ProjectClient projectId={Number(projectId)} />
      )}
    </ExpertShell>
  );
}
