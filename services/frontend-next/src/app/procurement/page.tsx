import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { RequestsClient } from "@/components/company-procurement/RequestsClient";
import { LockedScreen } from "@/components/expert-procurement/ui";
import { requireCompanyUser } from "@/lib/session";

/**
 * Заявки дизайнеров в каталожных категориях компании. Фильтры ленты хранятся в URL.
 */

export const metadata: Metadata = {
  title: "Заявки от дизайнеров — Кабинет компании",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function CompanyProcurementPage({
  searchParams,
}: {
  searchParams: Promise<{ request?: string | string[] }>;
}) {
  // Письма и пуши до 2026-11-13 вели сюда с ?request=N, а список этот параметр не читает:
  // такая ссылка открывала только список. Ведём её на карточку заявки.
  const legacy = (await searchParams).request;
  if (typeof legacy === "string" && /^[1-9]\d{0,9}$/.test(legacy)) {
    redirect(`/procurement/${legacy}`);
  }
  const { user, company, emailStatus, offline } = await requireCompanyUser("/procurement");
  // Показываем причину недоступности ленты, когда статус компании известен.
  const locked = company?.is_verified === false || company?.is_published === false;

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/procurement"
      emailStatus={emailStatus}
      offline={offline}
    >
      {locked ? <LockedScreen audience="company" /> : <RequestsClient />}
    </CabinetShell>
  );
}
