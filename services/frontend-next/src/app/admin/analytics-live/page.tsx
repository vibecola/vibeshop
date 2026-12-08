import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { LiveClient } from "./LiveClient";

/**
 * Живой поток событий аналитики — /admin/analytics-live.
 *
 * Экран для проверки приложения: разработчик тыкает карточки и кнопки в сборке
 * и тут же видит, доехало ли событие, с каким `action`, `source` и
 * `attributes`, и не отбраковано ли оно антинакруткой. Предшественницы в
 * FastAPI у страницы нет — до сих пор это делалось запросами в БД руками.
 *
 * **Это не второй дашборд, и числа здесь не сходятся с /analytics.** Тот
 * считает дневные агрегаты, которые складываются раз в сутки по Москве; этот
 * читает сырую таблицу событий за последние минуты, вместе с нагрузочными и
 * незачтёнными событиями. Оба факта написаны на самом экране — рядом с
 * числами, а не в этом комментарии.
 *
 * Гейт обязателен: nginx отдаёт путь прямо сюда, admin-guard.js половины
 * FastAPI запроса уже не видит. Ручка тоже админская, и обязана такой
 * оставаться — у живого отчёта нет фильтра по владельцу, он про весь поток
 * сразу, включая чужие device_id.
 *
 * Данные грузятся только в браузере, первый кадр с сервера не берётся вовсе:
 * страница опрашивает поток раз в секунду, и кадр, посчитанный до TTFB, устареет
 * раньше, чем доедет.
 */

export const metadata: Metadata = {
  title: "Живой поток событий — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminAnalyticsLivePage() {
  const { user } = await requireAdminUser("/admin/analytics-live");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/analytics-live">
        <LiveClient />
      </AdminShell>
    </UiProviders>
  );
}
