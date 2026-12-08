import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { MasterWorksClient } from "./MasterWorksClient";

/**
 * Словарь работ мастеров — /admin/master-works.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и `protect_dashboard_html`
 * половины FastAPI запроса уже не видит.
 */

export const metadata: Metadata = {
  title: "Работы мастеров — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminMasterWorksPage() {
  const { user } = await requireAdminUser("/admin/master-works");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/master-works">
        <MasterWorksClient />
      </AdminShell>
    </UiProviders>
  );
}
