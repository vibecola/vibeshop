import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { AppVersionsClient } from "./AppVersionsClient";

/**
 * Версии приложения — /admin/app-versions.
 *
 * Пороги, по которым мобильный клиент на старте решает, предлагать обновление,
 * настаивать на нём или не пускать вовсе. Соседний `/admin/app-installs` — про
 * другое и по другим данным: там постбэки AppMetrica о том, сколько раз
 * приложение поставили. Общего хранилища у них нет, и типы не делятся.
 *
 * Гейт обязателен: nginx отдаёт путь прямо сюда, admin-guard.js половины
 * FastAPI этот запрос уже не видит.
 */

export const metadata: Metadata = {
  title: "Версии приложения — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminAppVersionsPage() {
  const { user } = await requireAdminUser("/admin/app-versions");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/app-versions">
        <AdminPage
          title="Версии приложения"
          description="Публикация релизов и управление поддержкой старых версий iOS и Android"
        >
          <AppVersionsClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
