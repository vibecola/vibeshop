import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { AppInstallsClient } from "./AppInstallsClient";

/**
 * Установки приложения по партнёрским ссылкам — /admin/app-installs.
 *
 * Страницы-предшественницы на половине FastAPI нет: постбэк AppMetrica завели
 * вместе с реферальной ссылкой на карточке компании, а смотреть собранное до
 * сих пор было негде — только `GET /api/admin/analytics/installs` руками.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и admin-guard.js на
 * половине FastAPI запрос уже не видит. Ручка отчёта тоже админская, но
 * страница не должна показывать свой каркас гостю, чтобы потом получить 403 в
 * первом же запросе.
 *
 * Отчёт грузится в браузере: период и фильтр по компании переключают
 * постоянно, и первый поход в аналитику на сервере встал бы перед TTFB ради
 * чисел, которые тут же перезапросят.
 */

export const metadata: Metadata = {
  title: "Установки приложения — Панель администратора",
  robots: { index: false, follow: false },
};

/**
 * Сегодня по Москве — тем же поясом, которым режутся сутки в аналитике
 * (services/analytics/internal/aggday). Считается на сервере и уезжает пропсом,
 * чтобы `max` у полей даты не разъезжался с границами отчёта у зрителя из
 * другого пояса.
 */
const MSK_DAY = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Europe/Moscow",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

export default async function AdminAppInstallsPage() {
  const { user } = await requireAdminUser("/admin/app-installs");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/app-installs">
        <AppInstallsClient today={MSK_DAY.format(new Date())} />
      </AdminShell>
    </UiProviders>
  );
}
