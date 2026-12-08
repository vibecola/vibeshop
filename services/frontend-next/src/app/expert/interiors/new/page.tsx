import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { ProjectEditor } from "@/components/expert-projects/editor/ProjectEditor";
import { INTERIOR_SCOPE } from "@/lib/expert-project-scope";
import { requireSpecialistUser } from "@/lib/session";

/**
 * Новый сборный интерьер — порт templates/experts/idea_edit.html в режиме
 * создания.
 *
 * Данных для первого кадра нет: форма пустая, справочник характеристик и
 * каталог товаров подтягиваются в браузере.
 */

export const metadata: Metadata = {
  title: "Новый интерьер — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function NewInteriorPage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/interiors/new");

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/interiors"
      emailStatus={emailStatus}
      offline={offline}
      editor
    >
      <ProjectEditor scope={INTERIOR_SCOPE} mode="create" />
    </ExpertShell>
  );
}
