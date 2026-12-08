import type { Metadata } from "next";

import { ArticlesClient } from "@/app/expert/articles/ArticlesClient";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { ADMIN_ARTICLES_SCOPE } from "@/lib/articles-scope";
import { requireAdminUser } from "@/lib/session";

/**
 * Все статьи площадки — `/admin/articles`. Вкладка над списком сужает их до
 * статей Благоустрой (`authorTabs` в области).
 *
 * Экран тот же, что у специалиста: `ArticlesClient` — тот самый файл, который
 * открывается по `/expert/articles`. На FastAPI это уже было так, только
 * различия ехали контекстом Jinja (`is_admin`, `article_api_base`,
 * `article_typesense_filter` и ещё четыре параметра) в один шаблон
 * `experts/articles_list.html`. Здесь они едут областью
 * `ADMIN_ARTICLES_SCOPE`, и это единственное, чем отличается вызов.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и `admin-guard.js` на
 * половине FastAPI запрос уже не видит. Своих правил страница не выводит.
 *
 * `AdminPage` здесь намеренно нет, хотя у соседних админских экранов он есть:
 * заголовок и сводку рисует сам список, и второй заголовок над ним читался бы
 * как два разных названия одной страницы. Так же устроен общий пульт импорта
 * (`/admin/companies/{id}/catalog-import`).
 *
 * Список идёт в Typesense из браузера по временному админскому ключу, поэтому
 * сервер отдаёт только оболочку.
 */

export const metadata: Metadata = {
  title: "Статьи — Панель администратора",
  robots: { index: false, follow: false },
};

// Страница персональная: и меню, и бейдж обращений зависят от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function AdminArticlesPage() {
  const { user } = await requireAdminUser("/admin/articles");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/articles">
        <ArticlesClient scope={ADMIN_ARTICLES_SCOPE} />
      </AdminShell>
    </UiProviders>
  );
}
