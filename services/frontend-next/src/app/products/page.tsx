import type { Metadata } from "next";
import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { initialProductsQuery } from "@/lib/products";
import { requireCompanyUser } from "@/lib/session";
import { companyHiddenReasons } from "@/lib/visibility";
import { ProductsClient } from "./ProductsClient";

/**
 * Товары компании — порт templates/companies/products.html.
 *
 * Гейт здесь обязателен: nginx отдаёт /products прямо этому сервису, и
 * middleware protect_dashboard_html на половине FastAPI запрос уже не видит.
 * Своей проверки страница не изобретает — та же requireCompanyUser, что у
 * /analytics.
 *
 * Сам список грузится в браузере: он идёт в Typesense по временному ключу
 * компании, и делать этот поход на сервере значило бы поставить его перед TTFB
 * ради данных, которые всё равно перезапрашиваются на каждый фильтр.
 */

export const metadata: Metadata = {
  title: "Товары — Кабинет компании",
  robots: { index: false, follow: false },
};

export default async function ProductsPage({
  searchParams,
}: {
  searchParams: Promise<{
    folder?: string | string[];
    status?: string | string[];
    page?: string | string[];
  }>;
}) {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/products");

  // Причины «покупатели не видят ваши товары» считает сервер: карточка компании
  // уже получена гейтом, и второй поход за ней из браузера был бы лишним. Когда
  // api-server промолчал, company приходит null, и причин нет: обещать человеку
  // «ваши товары не видны» на основании молчания нельзя.
  const hiddenReasons = companyHiddenReasons(company);

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/products"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ProductsClient
        initialQuery={initialProductsQuery(await searchParams)}
        hiddenReasons={hiddenReasons}
      />
    </CabinetShell>
  );
}
