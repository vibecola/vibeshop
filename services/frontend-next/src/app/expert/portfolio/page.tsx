import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { ProjectListClient } from "@/components/expert-projects/ProjectListClient";
import { PORTFOLIO_SCOPE } from "@/lib/expert-project-scope";
import { pageFromParam } from "@/lib/products";
import { requireSpecialistUser } from "@/lib/session";
import { specialistHiddenReasons } from "@/lib/visibility";

/**
 * Портфолио специалиста — порт templates/experts/projects_list.html и
 * static/js/projects-list.js.
 *
 * Гейт обязателен: nginx отдаёт /expert/portfolio прямо этому сервису, и
 * middleware protect_dashboard_html на половине FastAPI запрос уже не видит.
 * Своих правил страница не выводит — та же `requireSpecialistUser`, что у
 * остальных экранов кабинета эксперта.
 *
 * Сервер рисует только каркас: список проектов идёт в Typesense по временному
 * ключу специалиста и грузится из браузера. Ставить этот поход перед TTFB
 * незачем — страница закрыта авторизацией, краулеру её всё равно не видно
 * (`noindex` тремя способами: Disallow на /expert/, X-Robots-Tag в
 * next.config.ts и метаданные ниже), а выдача всё равно перезапрашивается на
 * каждый фильтр. Пока она едет, на месте сетки стоит скелетон — ровно как в
 * оригинале.
 *
 * Сам список общий со сборными интерьерами: там та же коллекция и та же сетка,
 * различает разделы область `PORTFOLIO_SCOPE` / `INTERIOR_SCOPE`.
 */

export const metadata: Metadata = {
  title: "Портфолио — Кабинет специалиста",
  robots: { index: false, follow: false },
};

// Страница персональная: и меню, и баннеры зависят от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function ExpertPortfolioPage({
  searchParams,
}: {
  searchParams: Promise<{ page?: string | string[] }>;
}) {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/portfolio");

  // Причины «ваши работы не видны» считает сервер: карточку специалиста гейт
  // уже получил, второй поход за ней из браузера был бы лишним. Когда
  // api-server промолчал, specialist приходит null, и причин нет: обещать
  // человеку «ваши работы не видны» на основании молчания нельзя.
  const hiddenReasons = specialistHiddenReasons(specialist);
  const { page } = await searchParams;

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/portfolio"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ProjectListClient
        scope={PORTFOLIO_SCOPE}
        hiddenReasons={hiddenReasons}
        initialPage={pageFromParam(page)}
      />
    </ExpertShell>
  );
}
