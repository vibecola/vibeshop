import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { loadInitialProduct } from "@/lib/analytics.server";
import { requireCompanyUser } from "@/lib/session";
import { ProductClient } from "./ProductClient";

export const metadata: Metadata = {
  title: "Аналитика товара",
  // Кабинет. nginx на этот путь X-Robots-Tag не ставит — его ставил middleware
  // FastAPI, до которого запрос больше не доходит.
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ProductAnalyticsPage({
  params,
}: {
  params: Promise<{ productId: string }>;
}) {
  const { productId: raw } = await params;
  const productId = Number(raw);

  const { user, company, emailStatus, offline } = await requireCompanyUser(`/analytics/products/${raw}`);

  const companyId = company?.id ?? null;

  // Нечисловой id до api-server доводить незачем — там он всё равно 422.
  // Компания без профиля тоже приводится к 404: ручкам аналитики нечего
  // проверять без company_id, а «пустая страница товара» ничего не объясняет.
  if (!Number.isInteger(productId) || productId <= 0 || !companyId) {
    notFound();
  }

  const initial = await loadInitialProduct(companyId, productId);

  // Чужой или несуществующий товар — 404 от api-server, и здесь он остаётся
  // 404: подтверждать перебором id, что товар с таким номером у кого-то есть,
  // мы не обязаны. Лежащая аналитика — не этот случай: там `failed`, и
  // страница рисует «временно недоступна» с кнопкой повтора.
  if (initial.notFound) {
    notFound();
  }

  return (
    <CabinetShell
      user={user}
      company={company}
      emailStatus={emailStatus}
      offline={offline}
      current="/analytics"
    >
      <ProductClient
        companyId={companyId}
        productId={productId}
        initial={initial}
      />
    </CabinetShell>
  );
}
