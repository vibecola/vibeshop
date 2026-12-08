import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { requireAdminUser } from "@/lib/session";

import { FeedPreviewClient } from "./FeedPreviewClient";

/**
 * Лента в приложении — /admin/feed-preview.
 *
 * Раньше это была отдельная страница только для дева: api-server отдавал её под
 * /ghyenfgfk/, куда dev.conf не ведёт, и открытая файлом она упиралась в CORS.
 * Теперь это экран админки при любом ENV, админский с обеих сторон: гейт
 * здесь, чтобы гость не увидел каркас, и `require_admin` на api-server,
 * потому что закрыть саму ручку может только он. Сами ленты публичные и
 * подписи не требуют — закрыт служебный экран, а не данные.
 *
 * Переключатель на странице решает, какую ленту смотреть — проекты или товары;
 * ручка ходит в настоящую ленту приложения по параметру `feed`.
 *
 * Содержимое грузится в браузере: ленту, вкладку и размер страницы переключают
 * постоянно, а дозагрузка всё равно идёт курсором с клиента.
 */

export const metadata: Metadata = {
  title: "Ленты в приложении — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminFeedPreviewPage() {
  const { user } = await requireAdminUser("/admin/feed-preview");

  return (
    <AdminShell user={user} current="/admin/feed-preview">
      <FeedPreviewClient />
    </AdminShell>
  );
}
