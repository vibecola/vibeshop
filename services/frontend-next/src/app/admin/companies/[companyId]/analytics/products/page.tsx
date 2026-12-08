import type { Metadata } from "next";

import { ProductsClient } from "@/app/analytics/products/ProductsClient";
import { loadInitialProductsList } from "@/lib/analytics.server";

import { AdminAnalyticsChrome, openAdminAnalytics } from "../chrome";

export const metadata: Metadata = {
  title: "Аналитика товаров компании — Панель администратора",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminCompanyProductsAnalyticsPage({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId: raw } = await params;
  const { companyId, user, companyName } = await openAdminAnalytics(
    raw,
    `/admin/companies/${raw}/analytics/products`,
  );

  const { products, failed } = await loadInitialProductsList(companyId);

  return (
    <AdminAnalyticsChrome
      user={user}
      companyId={companyId}
      companyName={companyName}
      crumb="Товары"
    >
      <ProductsClient
        companyId={companyId}
        initial={{
          items: products?.items ?? [],
          total: products?.total ?? 0,
          failed,
        }}
      />
    </AdminAnalyticsChrome>
  );
}
