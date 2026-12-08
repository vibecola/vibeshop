import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminProjectEditor } from "@/components/admin/AdminProjectEditor";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { ADMIN_INTERIORS_SCOPE } from "@/lib/admin-project-scope";
import { requireAdminUser } from "@/lib/session";

/**
 * Правка интерьера редакции — порт templates/admin/edit_interior.html.
 *
 * Карточка грузится в браузере: гейту нужен пользователь, а форме — полный
 * проект со всеми списками. Отдать его отсюда значило бы держать два источника
 * правды об одной записи.
 *
 * Нечисловой сегмент отсекается сразу: иначе `/admin/interiors/new` мог бы
 * прийти сюда, если статический маршрут когда-нибудь уедет.
 */

export const metadata: Metadata = {
  title: "Редактирование интерьера — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminEditInteriorPage({
  params,
}: {
  params: Promise<{ projectId: string }>;
}) {
  const { projectId } = await params;
  if (!/^\d+$/.test(projectId)) notFound();

  const { user } = await requireAdminUser(`/admin/interiors/${projectId}/edit`);

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/interiors">
        <AdminProjectEditor
          scope={ADMIN_INTERIORS_SCOPE}
          mode="edit"
          projectId={Number(projectId)}
        />
      </AdminShell>
    </UiProviders>
  );
}
