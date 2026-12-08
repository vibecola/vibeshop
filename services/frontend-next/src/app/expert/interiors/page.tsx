import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { ProjectListClient } from "@/components/expert-projects/ProjectListClient";
import { INTERIOR_SCOPE } from "@/lib/expert-project-scope";
import { pageFromParam } from "@/lib/products";
import { requireSpecialistUser } from "@/lib/session";
import { specialistHiddenReasons } from "@/lib/visibility";

/**
 * Сборные интерьеры специалиста — порт templates/experts/ideas.html и
 * static/js/ideas-list.js.
 *
 * Гейт обязателен: nginx отдаёт /expert/interiors прямо этому сервису, и
 * middleware protect_dashboard_html на половине FastAPI запрос уже не видит.
 * `requireSpecialistUser` уводит отсюда мастеров: интерьеров у них нет, и
 * спрятанный пункт меню сам по себе от прямой ссылки не защищает.
 *
 * Экран общий с портфолио — та же коллекция Typesense, та же сетка, тот же
 * поиск. Различает разделы область `INTERIOR_SCOPE`: `is_idea`, адреса и
 * подписи.
 */

export const metadata: Metadata = {
  title: "Сборные интерьеры — Кабинет специалиста",
  robots: { index: false, follow: false },
};

// Страница персональная: и меню, и баннеры зависят от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function ExpertInteriorsPage({
  searchParams,
}: {
  searchParams: Promise<{ page?: string | string[] }>;
}) {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/interiors");

  // Причины считает сервер: карточка специалиста у гейта уже есть. Молчание
  // api-server отдаёт specialist как null, и тогда причин нет: обещать человеку
  // «ваши интерьеры не видны» на основании молчания нельзя.
  const hiddenReasons = specialistHiddenReasons(specialist);
  const { page } = await searchParams;

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/interiors"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ProjectListClient
        scope={INTERIOR_SCOPE}
        hiddenReasons={hiddenReasons}
        initialPage={pageFromParam(page)}
      />
    </ExpertShell>
  );
}
