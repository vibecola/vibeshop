import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { VisualSearchClient } from "./VisualSearchClient";

/**
 * Поиск по фото — /admin/visual-search.
 *
 * Экран одной настройки: порог похожести, ниже которого товар не показывается
 * в выдаче поиска по фотографии. Больше у фотопоиска настраивать нечего, и это
 * не признак незаконченной страницы: подбор считает `visual_search` в
 * api-server, а порог — единственное, что у него вынесено наружу.
 *
 * Гейт обязателен: nginx отдаёт путь прямо сюда, и admin-guard.js половины
 * FastAPI этот запрос уже не видит.
 */

export const metadata: Metadata = {
  title: "Поиск по фото — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminVisualSearchPage() {
  const { user } = await requireAdminUser("/admin/visual-search");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/visual-search">
        <AdminPage
          title="Поиск по фото"
          description="Настройка минимального сходства товаров в результатах поиска по изображению"
        >
          <VisualSearchClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
