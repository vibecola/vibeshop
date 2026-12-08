import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminProjectsClient } from "@/components/admin/AdminProjectsClient";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { adminSpecialistProjectsScope } from "@/lib/admin-project-scope";
import { requireAdminUser } from "@/lib/session";

/**
 * Работы одного специалиста глазами админа — порт
 * templates/admin/interiors.html без флага `is_admin_authored`.
 *
 * Экран тот же, что у интерьеров редакции; различает их область. Область
 * собирается здесь, на сервере, и уезжает в клиент готовым объектом: через эту
 * границу проходят данные, но не функции.
 *
 * Нечисловой id отсекается сразу: рядом живут `/admin/specialists/priority` и
 * другие литералы, и без проверки этот маршрут перехватил бы их.
 */

export const metadata: Metadata = {
  title: "Проекты специалиста — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminSpecialistProjectsPage({
  params,
}: {
  params: Promise<{ specialistId: string }>;
}) {
  const { specialistId } = await params;
  if (!/^\d+$/.test(specialistId)) notFound();

  const { user } = await requireAdminUser(
    `/admin/specialists/${specialistId}/projects`,
  );

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/specialists">
        <AdminProjectsClient scope={adminSpecialistProjectsScope(Number(specialistId))} />
      </AdminShell>
    </UiProviders>
  );
}
