import type { Metadata } from "next";

import { AdminProjectsClient } from "@/components/admin/AdminProjectsClient";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { ADMIN_INTERIORS_SCOPE } from "@/lib/admin-project-scope";
import { requireAdminUser } from "@/lib/session";

/**
 * Интерьеры, собранные редакцией — порт templates/admin/interiors.html и
 * admin_static/js/admin-interiors.js в режиме `is_admin_authored`.
 *
 * Экран общий с работами специалиста: различия приезжают областью
 * (`ADMIN_INTERIORS_SCOPE`) — фильтр выдачи, адреса, подписи. В Jinja это уже
 * был один шаблон на два раздела, только разводился он флагом в контексте.
 */

export const metadata: Metadata = {
  title: "Сборные интерьеры — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminInteriorsPage() {
  const { user } = await requireAdminUser("/admin/interiors");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/interiors">
        <AdminProjectsClient scope={ADMIN_INTERIORS_SCOPE} />
      </AdminShell>
    </UiProviders>
  );
}
