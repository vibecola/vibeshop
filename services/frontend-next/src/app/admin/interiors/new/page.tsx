import type { Metadata } from "next";

import { AdminProjectEditor } from "@/components/admin/AdminProjectEditor";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { ADMIN_INTERIORS_SCOPE } from "@/lib/admin-project-scope";
import { requireAdminUser } from "@/lib/session";

/**
 * Новый интерьер редакции — порт templates/admin/edit_interior.html в режиме
 * создания.
 *
 * Данных для первого кадра нет: форма пустая, справочник характеристик и
 * каталог товаров подтягиваются в браузере.
 */

export const metadata: Metadata = {
  title: "Новый интерьер — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminNewInteriorPage() {
  const { user } = await requireAdminUser("/admin/interiors/new");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/interiors">
        <AdminProjectEditor scope={ADMIN_INTERIORS_SCOPE} mode="create" />
      </AdminShell>
    </UiProviders>
  );
}
