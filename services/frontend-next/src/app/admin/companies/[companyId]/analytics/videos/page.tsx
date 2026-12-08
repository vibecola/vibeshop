import type { Metadata } from "next";

import { VideosClient } from "@/app/analytics/videos/VideosClient";
import { loadInitialVideos } from "@/lib/analytics.server";

import { AdminAnalyticsChrome, openAdminAnalytics } from "../chrome";

export const metadata: Metadata = {
  title: "Аналитика роликов компании — Панель администратора",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminCompanyVideosAnalyticsPage({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId: raw } = await params;
  const { companyId, user, companyName } = await openAdminAnalytics(
    raw,
    `/admin/companies/${raw}/analytics/videos`,
  );

  const { videos, failed } = await loadInitialVideos(companyId);

  return (
    <AdminAnalyticsChrome
      user={user}
      companyId={companyId}
      companyName={companyName}
      crumb="Ролики"
    >
      <VideosClient companyId={companyId} initial={{ items: videos?.items ?? [], failed }} />
    </AdminAnalyticsChrome>
  );
}
