import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { apiGetAuthed } from "@/lib/api";
import { requireAdminUser } from "@/lib/session";
import type { OnlineHistory } from "@/lib/app-audience";
import { periodRange } from "@/lib/format";

import { AudienceClient } from "./AudienceClient";

/**
 * Аудитория приложения — /admin/app-audience.
 *
 * Сколько устройств пользуется приложением сейчас, сколько было по дням и в
 * какие часы, сколько времени проводят и сколько аккаунтов зарегистрировано.
 * Предшественницы в FastAPI у страницы нет: аудиторного числа не
 * было ни в кабинете, ни в админке, потому что уникальные в дневных агрегатах
 * считаются НА ОБЪЕКТ и не складываются — зритель, открывший два товара,
 * посчитан дважды. Под экраном поэтому свой агрегат (миграция 026 сервиса
 * аналитики), а не новый запрос к старым таблицам.
 *
 * Гейт обязателен: nginx отдаёт путь прямо сюда, admin-guard.js половины
 * FastAPI запроса уже не видит. Ручки тоже админские и обязаны такими
 * оставаться — фильтра по владельцу у отчёта нет, он про весь поток сразу,
 * включая чужие device_id.
 *
 * Первый кадр истории берётся на сервере, в отличие от живого потока: история
 * за месяц к TTFB не устареет, а пустой график на первой отрисовке выглядит
 * как «данных нет». Число «сейчас» с сервера НЕ берётся — оно устареет раньше,
 * чем доедет, и его считает браузер сразу после гидратации.
 */

const DEFAULT_DAYS = 30;

export const metadata: Metadata = {
  title: "Аудитория приложения — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminAppAudiencePage() {
  const { user } = await requireAdminUser("/admin/app-audience");

  const { from, to } = periodRange(DEFAULT_DAYS);
  const result = await apiGetAuthed<OnlineHistory>(
    `/api/admin/analytics/online/history?date_from=${from}&date_to=${to}&with_hours=true`,
  );

  // Сбой аналитики страницу не роняет: экран отрисует оболочку и перезапросит
  // историю сам. Аналитика не критический путь — это правило всего сервиса.
  const initialHistory = result.status === "authenticated" ? result.data : null;

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/app-audience">
        <AudienceClient initialHistory={initialHistory} initialDays={DEFAULT_DAYS} />
      </AdminShell>
    </UiProviders>
  );
}
