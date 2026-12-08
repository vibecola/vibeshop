import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { VideosClient } from "@/components/videos/VideosClient";
import { requireSpecialistUser } from "@/lib/session";
import { SPECIALIST_VIDEOS_SCOPE } from "@/lib/videos-scope";

/**
 * Ролики специалиста — порт experts/videos.html и того же
 * static/js/cabinet-videos.js, что обслуживал кабинет компании.
 *
 * Гейт обязателен: nginx отдаёт /expert/videos прямо этому сервису, и
 * middleware `protect_dashboard_html` на половине FastAPI запрос уже не видит.
 * Своих правил страница не выводит — та же `requireSpecialistUser`, что у
 * остальных экранов кабинета эксперта. Мастеров она сюда пускает намеренно:
 * ролики грузят и эксперты, и мастера, поэтому `/expert/videos` не стоит в
 * `MASTER_BLOCKED_ROUTES` и пункт меню виден обеим ролям.
 *
 * Экран общий с `/videos`: та же коллекция Typesense, тот же ключ поиска, те же
 * ручки `/api/video-posts/me/*`. Различают кабинеты только подписи, и они
 * приезжают областью `SPECIALIST_VIDEOS_SCOPE` — см. `src/lib/videos-scope.ts`.
 * Чьи ролики показать, страница не решает: `author_type` и `author_id` зашиты
 * в подпись ключа `/api/search/key/video-author` по сессии.
 *
 * Данных с сервера здесь не приходит вовсе. Список всё равно перезапрашивается
 * на каждую вкладку и каждый символ в поиске, так что ставить первый такой
 * поход перед TTFB не за что. Сервер решает только «кто пришёл».
 */

export const metadata: Metadata = {
  title: "Мои видео — Кабинет специалиста",
  robots: { index: false, follow: false },
};

// Страница персональная: меню кабинета зависит от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function ExpertVideosPage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/videos");

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/videos"
      emailStatus={emailStatus}
      offline={offline}
    >
      <VideosClient scope={SPECIALIST_VIDEOS_SCOPE} />
    </ExpertShell>
  );
}
