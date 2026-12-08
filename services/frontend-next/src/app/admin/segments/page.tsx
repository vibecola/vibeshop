import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { SegmentsClient } from "./SegmentsClient";

/**
 * Сегменты специалистов — /admin/segments.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и `protect_dashboard_html`
 * половины FastAPI запроса уже не видит.
 */

export const metadata: Metadata = {
  title: "Сегменты специалистов — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminSegmentsPage() {
  const { user } = await requireAdminUser("/admin/segments");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/segments">
        <SegmentsClient />
      </AdminShell>
    </UiProviders>
  );
}
