import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { VideosClient } from "@/components/videos/VideosClient";
import { requireAdminUser } from "@/lib/session";
import { ADMIN_VIDEOS_SCOPE } from "@/lib/videos-scope";

/**
 * Ролики редакции — порт templates/admin/videos.html и
 * admin_static/js/admin-videos.js.
 *
 * Экрана здесь своего нет: это тот же `VideosClient`, который открывают
 * `/videos` и `/expert/videos`. И в оригинале различий было немного, но они уже
 * начали расходиться: `admin-videos.js` — это `cabinet-videos.js`, переписанный
 * заново ради двух действий, и вместе с ними он унёс свою сетку, свой плеер,
 * свою загрузку и свои модалки. Здесь два действия приезжают областью
 * `ADMIN_VIDEOS_SCOPE`, а остальные девятьсот строк остаются одни на три
 * раздела.
 *
 * Чьи ролики показывать, страница не решает: `author_type` и `author_id` зашиты
 * в подпись ключа `/api/search/key/video-author` по сессии, и у админа
 * `resolve_author` отвечает парой («admin», id пользователя). То есть это
 * ролики самой редакции, а не всё, что загрузили на площадке. Чужие ролики
 * размечают в очереди модерации — `/admin/videos/moderation`.
 *
 * `AdminPage` тут нет намеренно: заголовок, счётчик и поиск экран рисует сам,
 * и второй заголовок над ним был бы просто вторым заголовком.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и admin-guard.js на
 * половине FastAPI запрос уже не видит. `UiProviders` — потому что `AdminShell`
 * их не включает, а экран зовёт и подтверждение, и уведомления.
 */

export const metadata: Metadata = {
  title: "Видео — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminVideosPage() {
  const { user } = await requireAdminUser("/admin/videos");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/videos">
        <VideosClient scope={ADMIN_VIDEOS_SCOPE} />
      </AdminShell>
    </UiProviders>
  );
}
