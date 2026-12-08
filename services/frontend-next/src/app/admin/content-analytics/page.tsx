import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { ContentAnalyticsClient } from "./ContentAnalyticsClient";

/**
 * Аналитика контента платформы — /admin/content-analytics.
 *
 * Предшественницы на половине FastAPI нет: статьи и ролики собирали события с
 * самого начала (`article_read`, `video_view`, показы карточек), но прочитать
 * собранное было негде — ни в кабинете, ни в админке. Экран отвечает на два
 * вопроса, которых нет больше нигде: **насколько глубоко читают статью** и
 * **досматривают ли ролик**.
 *
 * Экран глобальный, а не под компанией, и это следствие данных, а не выбор
 * вёрстки: у статьи нет `company_id` вовсе (автор — специалист или админ), у
 * ролика автор полиморфный. Разрезать отчёт по владельцу нечем.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и admin-guard.js на
 * половине FastAPI запрос уже не видит.
 *
 * Данные грузятся в браузере: период, сортировку и вкладку переключают
 * постоянно, и первый поход в аналитику на сервере встал бы перед TTFB ради
 * чисел, которые тут же перезапросят.
 */

export const metadata: Metadata = {
  title: "Аналитика контента — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminContentAnalyticsPage() {
  const { user } = await requireAdminUser("/admin/content-analytics");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/content-analytics">
        <ContentAnalyticsClient />
      </AdminShell>
    </UiProviders>
  );
}
