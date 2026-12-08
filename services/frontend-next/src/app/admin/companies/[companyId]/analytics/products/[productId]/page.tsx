import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ProductClient } from "@/app/analytics/products/[productId]/ProductClient";
import { loadInitialProduct } from "@/lib/analytics.server";

import { AdminAnalyticsChrome, openAdminAnalytics } from "../../chrome";

export const metadata: Metadata = {
  title: "Аналитика товара — Панель администратора",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminCompanyProductAnalyticsPage({
  params,
}: {
  params: Promise<{ companyId: string; productId: string }>;
}) {
  const { companyId: raw, productId: rawProduct } = await params;
  const productId = Number(rawProduct);

  const { companyId, user, companyName } = await openAdminAnalytics(
    raw,
    `/admin/companies/${raw}/analytics/products/${rawProduct}`,
  );

  if (!Number.isInteger(productId) || productId <= 0) notFound();

  const initial = await loadInitialProduct(companyId, productId);

  // Товар не этой компании или его нет — 404, как и в кабинете. Лежащая
  // аналитика — не этот случай: она приходит отдельным статусом и рисует
  // «временно недоступна» с кнопкой повтора.
  if (initial.notFound) notFound();

  return (
    <AdminAnalyticsChrome
      user={user}
      companyId={companyId}
      companyName={companyName}
      crumb="Товар"
    >
      <ProductClient companyId={companyId} productId={productId} initial={initial} />
    </AdminAnalyticsChrome>
  );
}
