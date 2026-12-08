import type { Metadata } from "next";

import { AnalyticsClient } from "@/app/analytics/AnalyticsClient";
import { loadInitialAnalytics } from "@/lib/analytics.server";

import { AdminAnalyticsChrome, openAdminAnalytics } from "./chrome";

export const metadata: Metadata = {
  title: "Аналитика компании — Панель администратора",
  robots: { index: false, follow: false },
};

// Числа персональные и считаются на каждый заход: кэшировать чужую сводку
// между админами и между периодами нечего.
export const dynamic = "force-dynamic";

export default async function AdminCompanyAnalyticsPage({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId: raw } = await params;
  const { companyId, user, companyName } = await openAdminAnalytics(
    raw,
    `/admin/companies/${raw}/analytics`,
  );

  const initial = await loadInitialAnalytics(companyId);

  return (
    <AdminAnalyticsChrome
      user={user}
      companyId={companyId}
      companyName={companyName}
      crumb="Аналитика"
    >
      <AnalyticsClient companyId={companyId} initial={initial} />
    </AdminAnalyticsChrome>
  );
}
