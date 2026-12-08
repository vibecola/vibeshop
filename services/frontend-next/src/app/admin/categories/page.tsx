import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { CategoriesClient } from "./CategoriesClient";

/**
 * Дерево категорий каталога — /admin/categories.
 *
 * Порт `templates/admin/categories.html` вместе с `admin-categories.js`.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и `admin-guard.js` на
 * половине FastAPI запроса уже не видит.
 *
 * Заголовок страницы рисует клиент, а не эта страница: в шапке стоят кнопки
 * «Скопировать каталог» и «Добавить категорию», а обе живут состоянием дерева.
 * Так же устроен соседний `/admin/catalog-attributes`.
 */

export const metadata: Metadata = {
  title: "Категории — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCategoriesPage() {
  const { user } = await requireAdminUser("/admin/categories");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/categories">
        <CategoriesClient />
      </AdminShell>
    </UiProviders>
  );
}
