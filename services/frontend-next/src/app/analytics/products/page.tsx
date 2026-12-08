import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { loadInitialProductsList } from "@/lib/analytics.server";
import { requireCompanyUser } from "@/lib/session";
import { ProductsClient } from "./ProductsClient";

export const metadata: Metadata = {
  title: "Аналитика товаров",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ProductsAnalyticsPage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/analytics/products");

  const companyId = company?.id ?? null;

  // Без профиля компании ручкам нечего проверять — владение считается по
  // company_id, и варианта «моя компания» у них нет.
  if (!companyId) notFound();

  const { products, failed } = await loadInitialProductsList(companyId);

  return (
    <CabinetShell
      user={user}
      company={company}
      emailStatus={emailStatus}
      offline={offline}
      current="/analytics"
    >
      <ProductsClient
        companyId={companyId}
        initial={{
          items: products?.items ?? [],
          total: products?.total ?? 0,
          failed,
        }}
      />
    </CabinetShell>
  );
}
