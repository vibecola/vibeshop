import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { RoomsClient } from "./RoomsClient";

/**
 * Комнаты — /admin/rooms.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и `protect_dashboard_html`
 * половины FastAPI запроса уже не видит.
 */

export const metadata: Metadata = {
  title: "Комнаты — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminRoomsPage() {
  const { user } = await requireAdminUser("/admin/rooms");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/rooms">
        <RoomsClient />
      </AdminShell>
    </UiProviders>
  );
}
