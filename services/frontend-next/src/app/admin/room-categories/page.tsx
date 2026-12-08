import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { RoomCategoriesClient } from "./RoomCategoriesClient";

/**
 * Категории комнат — /admin/room-categories.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и `protect_dashboard_html`
 * половины FastAPI запроса уже не видит.
 */

export const metadata: Metadata = {
  title: "Категории комнат — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminRoomCategoriesPage() {
  const { user } = await requireAdminUser("/admin/room-categories");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/room-categories">
        <RoomCategoriesClient />
      </AdminShell>
    </UiProviders>
  );
}
