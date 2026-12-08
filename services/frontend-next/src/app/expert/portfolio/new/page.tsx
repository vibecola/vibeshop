import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { ProjectEditor } from "@/components/expert-projects/editor/ProjectEditor";
import { PORTFOLIO_SCOPE } from "@/lib/expert-project-scope";
import { requireSpecialistUser } from "@/lib/session";

/**
 * Новый проект портфолио — порт templates/experts/projects.html в режиме
 * создания.
 *
 * Гейт тот же, что у списка: nginx отдаёт этот адрес сюда, и middleware
 * FastAPI запрос уже не видит. Данных для первого кадра нет вовсе — форма
 * пустая, справочник характеристик подтягивается в браузере.
 */

export const metadata: Metadata = {
  title: "Новый проект — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function NewProjectPage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/portfolio/new");

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/portfolio"
      emailStatus={emailStatus}
      offline={offline}
      editor
    >
      <ProjectEditor scope={PORTFOLIO_SCOPE} mode="create" />
    </ExpertShell>
  );
}
