import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { ProductsClient } from "./ProductsClient";
import { CatalogOverviewButton } from "./CatalogOverviewButton";

/**
 * Все товары площадки — /admin/products.
 *
 * Порт `templates/admin/all_products.html` вместе с `admin-all-products.js`.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и `admin-guard.js` на
 * половине FastAPI запроса уже не видит.
 *
 * Выдача грузится в браузере: она идёт в Typesense по временному админскому
 * ключу, и тащить этот поход на сервер значило бы поставить его перед TTFB ради
 * данных, которые перезапрашиваются на каждый фильтр.
 */

export const metadata: Metadata = {
  title: "Все товары — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminProductsPage() {
  const { user } = await requireAdminUser("/admin/products");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/products">
        <AdminPage
      width="full"
          title="Все товары"
          description="Товары всех компаний площадки"
          actions={<CatalogOverviewButton />}
        >
          <ProductsClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
