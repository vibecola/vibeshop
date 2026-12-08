import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { CitiesClient } from "./CitiesClient";

/**
 * Города — /admin/cities.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и `protect_dashboard_html`
 * половины FastAPI запроса уже не видит.
 */

export const metadata: Metadata = {
  title: "Города — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCitiesPage() {
  const { user } = await requireAdminUser("/admin/cities");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/cities">
        <CitiesClient />
      </AdminShell>
    </UiProviders>
  );
}
