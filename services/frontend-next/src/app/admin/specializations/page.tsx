import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { SpecializationsClient } from "./SpecializationsClient";

/**
 * Специализации — /admin/specializations.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и `protect_dashboard_html`
 * половины FastAPI запроса уже не видит.
 */

export const metadata: Metadata = {
  title: "Специализации — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminSpecializationsPage() {
  const { user } = await requireAdminUser("/admin/specializations");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/specializations">
        <SpecializationsClient />
      </AdminShell>
    </UiProviders>
  );
}
