import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { ProjectEditor } from "@/components/expert-projects/editor/ProjectEditor";
import { INTERIOR_SCOPE } from "@/lib/expert-project-scope";
import { requireSpecialistUser } from "@/lib/session";
import { specialistHiddenReasons } from "@/lib/visibility";

/**
 * Редактирование сборного интерьера.
 *
 * Интерьер грузится в браузере: страница за авторизацией, а первый кадр всё
 * равно занят скелетоном формы. Сервер проверяет две вещи — кто пришёл и похож
 * ли id на число. Нечисловой id это 404 сразу, без похода в api-server:
 * `/expert/interiors/abc/edit` не адрес интерьера, а опечатка.
 */

export const metadata: Metadata = {
  title: "Редактирование интерьера — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function EditInteriorPage({
  params,
}: {
  params: Promise<{ projectId: string }>;
}) {
  const { projectId } = await params;
  if (!/^\d+$/.test(projectId)) notFound();

  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    `/expert/interiors/${projectId}/edit`,
  );

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/interiors"
      emailStatus={emailStatus}
      offline={offline}
      editor
    >
      <ProjectEditor
        scope={INTERIOR_SCOPE}
        mode="edit"
        projectId={Number(projectId)}
        hiddenReasons={specialistHiddenReasons(specialist)}
      />
    </ExpertShell>
  );
}
