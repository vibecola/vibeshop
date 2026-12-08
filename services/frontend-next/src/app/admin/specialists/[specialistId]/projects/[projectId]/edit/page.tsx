import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminProjectEditor } from "@/components/admin/AdminProjectEditor";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { adminSpecialistProjectsScope } from "@/lib/admin-project-scope";
import { requireAdminUser } from "@/lib/session";

/**
 * Правка проекта специалиста админом — порт
 * templates/admin/edit_interior.html без флага `is_admin_authored`.
 *
 * Сюда же ведёт список «Все проекты площадки» (`/admin/projects`): у проекта
 * без метки редакции адрес правки один, и он в контексте специалиста.
 */

export const metadata: Metadata = {
  title: "Редактирование проекта — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminEditSpecialistProjectPage({
  params,
}: {
  params: Promise<{ specialistId: string; projectId: string }>;
}) {
  const { specialistId, projectId } = await params;
  if (!/^\d+$/.test(specialistId) || !/^\d+$/.test(projectId)) notFound();

  const { user } = await requireAdminUser(
    `/admin/specialists/${specialistId}/projects/${projectId}/edit`,
  );

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/specialists">
        <AdminProjectEditor
          scope={adminSpecialistProjectsScope(Number(specialistId))}
          mode="edit"
          projectId={Number(projectId)}
        />
      </AdminShell>
    </UiProviders>
  );
}
