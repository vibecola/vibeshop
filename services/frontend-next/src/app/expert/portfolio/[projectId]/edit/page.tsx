import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { ProjectEditor } from "@/components/expert-projects/editor/ProjectEditor";
import { PORTFOLIO_SCOPE } from "@/lib/expert-project-scope";
import { requireSpecialistUser } from "@/lib/session";
import { specialistHiddenReasons } from "@/lib/visibility";

/**
 * Редактирование проекта портфолио.
 *
 * Сам проект грузится в браузере — страница за авторизацией, краулеру её не
 * видно, а первый кадр всё равно занят скелетоном формы. Сервер проверяет
 * только две вещи: кто пришёл и похож ли id на число. Нечисловой id — это 404
 * сразу, без похода в api-server: `/expert/portfolio/abc/edit` не адрес
 * проекта, а опечатка.
 */

export const metadata: Metadata = {
  title: "Редактирование проекта — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function EditProjectPage({
  params,
}: {
  params: Promise<{ projectId: string }>;
}) {
  const { projectId } = await params;
  if (!/^\d+$/.test(projectId)) notFound();

  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    `/expert/portfolio/${projectId}/edit`,
  );

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/portfolio"
      emailStatus={emailStatus}
      offline={offline}
      editor
    >
      <ProjectEditor
        scope={PORTFOLIO_SCOPE}
        mode="edit"
        projectId={Number(projectId)}
        hiddenReasons={specialistHiddenReasons(specialist)}
      />
    </ExpertShell>
  );
}
