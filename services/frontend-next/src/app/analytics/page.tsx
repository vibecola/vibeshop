import type { Metadata } from "next";
import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { loadInitialAnalytics } from "@/lib/analytics.server";
import { requireCompanyUser } from "@/lib/session";
import { AnalyticsClient } from "./AnalyticsClient";

export const metadata: Metadata = {
  title: "Аналитика",
  // Кабинет. nginx на этот путь X-Robots-Tag не ставит — его ставил middleware
  // FastAPI, до которого запрос больше не доходит, — поэтому noindex объявляем
  // здесь. Второй барьер, Disallow в robots.txt, остаётся на месте.
  robots: { index: false, follow: false },
};

// Страница персональная: у каждой компании свои числа, и отдавать её из кэша
// нельзя ни между посетителями, ни между заходами.
export const dynamic = "force-dynamic";

export default async function AnalyticsPage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/analytics");

  const companyId = company?.id ?? null;

  // Первый кадр собирается здесь, а не в браузере: гейт доступа всё равно уже
  // сходил в api-server, куку он умеет прикладывать сам, и лишний круг
  // «отдали пустую страницу — она сходила через nginx обратно» ничего не
  // покупает, кроме мигания скелетонов.
  const initial = await loadInitialAnalytics(companyId);

  return (
    <CabinetShell
      user={user}
      company={company}
      emailStatus={emailStatus}
      offline={offline}
      current="/analytics"
    >
      <AnalyticsClient companyId={companyId} initial={initial} />
    </CabinetShell>
  );
}
