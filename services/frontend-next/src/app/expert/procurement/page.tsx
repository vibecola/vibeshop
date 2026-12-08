import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { ProjectsClient, type ProjectsFirstPage } from "@/components/expert-procurement/ProjectsClient";
import { LockedScreen } from "@/components/expert-procurement/ui";
import { apiGetAuthed } from "@/lib/api";
import { PROJECTS_PAGE_SIZE, type ProjectListResponse } from "@/lib/procurement";
import { requireSpecialistUser } from "@/lib/session";

/**
 * Комплектация дизайнера: список проектов. Мастеров уводит
 * `MASTER_BLOCKED_ROUTES`. `is_verified === null` значит «спросить не удалось»,
 * и экран без проверки показывается только на явное `false`.
 *
 * Первая страница активных читается здесь, на сервере: из браузера экран сначала
 * рисовал скелет с поиском и вкладками, а при первом входе через миг менял его на
 * пустой экран без них, и раздел моргал на каждом открытии.
 */

const FIRST_PAGE = `/api/procurement/projects?status=active&offset=0&limit=${PROJECTS_PAGE_SIZE}`;

/** null — не вышло, экран дочитает сам, как раньше. */
async function firstPage(): Promise<ProjectsFirstPage | null> {
  const active = await apiGetAuthed<ProjectListResponse>(FIRST_PAGE);
  if (active.status !== "authenticated") return null;
  if (active.data.total > 0) return { ...active.data, hasArchive: false };
  const archived = await apiGetAuthed<ProjectListResponse>(
    "/api/procurement/projects?status=archived&offset=0&limit=1",
  );
  if (archived.status !== "authenticated") return null;
  return { ...active.data, hasArchive: archived.data.total > 0 };
}

export const metadata: Metadata = {
  title: "Комплектация — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertProcurementPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/procurement");
  const locked = specialist?.is_verified === false;
  // Готовая страница нужна только адресу без отбора: с ним экран и так стоит с данными.
  const { tab, q, page } = await searchParams;
  const initial = locked || tab || q || page ? null : await firstPage();

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/procurement"
      emailStatus={emailStatus}
      offline={offline}
    >
      {locked ? <LockedScreen /> : <ProjectsClient initial={initial} />}
    </ExpertShell>
  );
}
