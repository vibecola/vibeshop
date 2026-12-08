import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { ProductDetailClient } from "@/components/expert-catalog/ProductDetailClient";
import { requireSpecialistUser } from "@/lib/session";

/**
 * Карточка товара в каталоге специалиста — порт
 * templates/experts/product_detail.html и static/js/product-detail.js.
 *
 * Гейт тот же, что у списка. В меню подсвечен «Каталог товаров»: карточка
 * принадлежит ему, и своего пункта у неё нет.
 *
 * Товар грузится из браузера, как и в оригинале: ручка `/api/products/{id}`
 * публичная, ответ не зависит от того, кто вошёл, и тащить его через серверный
 * рендер значило бы ждать api-server до первого байта страницы. Нечисловой
 * идентификатор — 404 здесь, не доходя до запроса: `/expert/catalog/abc` это
 * не товар, а опечатка в адресе.
 */

export const metadata: Metadata = {
  title: "Товар — Каталог",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertCatalogProductPage({
  params,
}: {
  params: Promise<{ productId: string }>;
}) {
  const { productId: raw } = await params;
  const productId = Number(raw);

  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    `/expert/catalog/${raw}`,
  );

  if (!Number.isInteger(productId) || productId <= 0) notFound();

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/catalog"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ProductDetailClient productId={productId} />
    </ExpertShell>
  );
}
