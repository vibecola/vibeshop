import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { requireSpecialistUser } from "@/lib/session";

import { AnalyticsClient } from "./AnalyticsClient";

/**
 * Аналитика специалиста — замена заглушки `templates/experts/analytics.html`.
 *
 * Оригинал переносить было нечего: там стояли четыре плитки с зашитыми в шаблон
 * числами («1 245», «+12%») под флагом `is_dev`, то есть экран показывал
 * выдуманные значения. Здесь всё приезжает из сервиса аналитики через
 * `/api/specialists/me/analytics/*`.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и middleware
 * `protect_dashboard_html` на половине FastAPI запрос уже не видит. Своих правил
 * страница не выводит — та же `requireSpecialistUser`, что у портфолио; она же
 * уводит мастеров, у которых портфолио и, значит, этой аналитики нет.
 *
 * Сервер рисует только каркас: все числа грузятся из браузера, на их месте
 * стоит скелетон. Ставить этот поход перед TTFB незачем — страница закрыта
 * авторизацией, краулеру её не видно, а каждый переключённый период всё равно
 * перезапрашивает те же ручки.
 */

export const metadata: Metadata = {
  title: "Аналитика — Кабинет специалиста",
  // Кабинет. nginx на этот путь X-Robots-Tag не ставит — его ставил middleware
  // FastAPI, до которого запрос больше не доходит, — поэтому noindex объявляем
  // здесь. Второй барьер, Disallow на /expert/ в robots.txt, остаётся на месте.
  robots: { index: false, follow: false },
};

// Страница персональная: и меню, и числа зависят от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function ExpertAnalyticsPage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/analytics");

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/analytics"
      emailStatus={emailStatus}
      offline={offline}
    >
      <AnalyticsClient />
    </ExpertShell>
  );
}
