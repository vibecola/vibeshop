import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminProjectEditor } from "@/components/admin/AdminProjectEditor";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { adminSpecialistProjectsScope } from "@/lib/admin-project-scope";
import { requireAdminUser } from "@/lib/session";

/**
 * Новый проект специалиста — порт templates/admin/edit_interior.html в режиме
 * создания, без флага `is_admin_authored`.
 *
 * Одно предупреждение про сервер: `/api/admin/projects` создаёт только
 * сборочные интерьеры, `is_idea` он ставит сам. Поэтому созданное здесь
 * попадает к специалисту в раздел интерьеров, а список этого экрана по
 * `is_idea` не сужен — иначе новая запись не появилась бы там, где её завели.
 */

export const metadata: Metadata = {
  title: "Новый проект специалиста — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminNewSpecialistProjectPage({
  params,
  searchParams,
}: {
  params: Promise<{ specialistId: string }>;
  searchParams: Promise<{ kind?: string }>;
}) {
  const { specialistId } = await params;
  if (!/^\d+$/.test(specialistId)) notFound();

  const { kind } = await searchParams;
  const initialKind = kind === "interior" ? "interior" : "portfolio";

  const { user } = await requireAdminUser(
    `/admin/specialists/${specialistId}/projects/new`,
  );

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/specialists">
        <AdminProjectEditor
          scope={adminSpecialistProjectsScope(Number(specialistId))}
          mode="create"
          initialKind={initialKind}
        />
      </AdminShell>
    </UiProviders>
  );
}
