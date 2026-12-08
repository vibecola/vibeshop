import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { requireSpecialistUser } from "@/lib/session";

import { ProjectClient } from "./ProjectClient";

/**
 * Аналитика одной работы.
 *
 * Сегмент динамический, но в адресе всегда число: работа адресуется id, а не
 * слагом. Нечисловой сегмент отдаёт 404 здесь, а не уезжает в api-server —
 * иначе ошибка в ссылке выглядела бы как «отчёты недоступны».
 */

export const metadata: Metadata = {
  title: "Аналитика работы — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertAnalyticsProjectPage({
  params,
}: {
  params: Promise<{ projectId: string }>;
}) {
  const { projectId } = await params;
  const id = Number(projectId);
  if (!Number.isInteger(id) || id <= 0) notFound();

  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    `/expert/analytics/projects/${id}`,
  );

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/analytics"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ProjectClient projectId={id} />
    </ExpertShell>
  );
}
