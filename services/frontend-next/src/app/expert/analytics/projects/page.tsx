import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { requireSpecialistUser } from "@/lib/session";

import { ProjectsClient } from "./ProjectsClient";

/**
 * Полный список работ с числами.
 *
 * Статический сегмент `projects` стоит рядом с динамическим `[projectId]`.
 * Next разрешает статический первым, поэтому `/expert/analytics/projects` — это
 * список, а `/expert/analytics/projects/12` — одна работа. Ничто в сборке об
 * этом не напоминает, так что после правки любого из двух маршрутов оба адреса
 * проверяются руками.
 */

export const metadata: Metadata = {
  title: "Работы в цифрах — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertAnalyticsProjectsPage() {
  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    "/expert/analytics/projects",
  );

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/analytics"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ProjectsClient />
    </ExpertShell>
  );
}
