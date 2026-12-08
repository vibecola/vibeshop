import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { SPECIALIST_ARTICLES_SCOPE } from "@/lib/articles-scope";
import { requireSpecialistUser } from "@/lib/session";

import { ArticlesClient } from "./ArticlesClient";

/**
 * Статьи специалиста — порт templates/experts/articles_list.html и
 * static/js/articles-list.js.
 *
 * Гейт обязателен: nginx отдаёт `/expert/articles` прямо этому сервису, и
 * middleware `protect_dashboard_html` на половине FastAPI запрос уже не видит.
 * Своих правил страница не выводит — та же `requireSpecialistUser`, что у
 * портфолио и аналитики.
 *
 * Сервер рисует только оболочку: список идёт в Typesense по временному ключу
 * специалиста и грузится из браузера. Ставить этот поход перед TTFB незачем —
 * страница закрыта авторизацией, краулеру её не видно, а выдача всё равно
 * перезапрашивается на каждый фильтр.
 */

export const metadata: Metadata = {
  title: "Мои статьи — Кабинет специалиста",
  robots: { index: false, follow: false },
};

// Страница персональная: и меню, и баннеры зависят от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function ExpertArticlesPage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/articles");

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/articles"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ArticlesClient scope={SPECIALIST_ARTICLES_SCOPE} />
    </ExpertShell>
  );
}
