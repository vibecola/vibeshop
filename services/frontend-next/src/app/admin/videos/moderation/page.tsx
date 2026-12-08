import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { ModerationClient } from "./ModerationClient";

/**
 * Очередь модерации роликов — порт templates/admin/video_moderation.html и
 * admin_static/js/admin-video-moderation.js.
 *
 * Соседний `/admin/videos` показывает ролики самой редакции: там админ автор.
 * Здесь он модератор и смотрит на чужое, поэтому и ключ поиска другой
 * (`/api/search/key/admin` против ключа автора), и ручки другие (админские
 * пути вместо `/me/*`). Это две роли на одном ресурсе, и в `routers/admin.py`
 * про них написано прямо: их легко перепутать при правках.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и admin-guard.js на
 * половине FastAPI запрос уже не видит. Список идёт в браузере: он читается из
 * Typesense по временному ключу и перезапрашивается на каждую вкладку и каждый
 * символ в поиске, так что ставить первый такой поход перед TTFB не за что.
 */

export const metadata: Metadata = {
  title: "Модерация видео — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminVideoModerationPage() {
  const { user } = await requireAdminUser("/admin/videos/moderation");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/videos/moderation">
        <AdminPage
          title="Модерация видео"
          description="Ролики компаний и специалистов: отсмотр и решение о публикации"
        >
          <ModerationClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
