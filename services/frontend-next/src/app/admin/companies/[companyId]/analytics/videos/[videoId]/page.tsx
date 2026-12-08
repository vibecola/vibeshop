import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { VideoClient } from "@/app/analytics/videos/[videoId]/VideoClient";
import { loadInitialVideo } from "@/lib/analytics.server";

import { AdminAnalyticsChrome, openAdminAnalytics } from "../../chrome";

export const metadata: Metadata = {
  title: "Аналитика ролика — Панель администратора",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminCompanyVideoAnalyticsPage({
  params,
}: {
  params: Promise<{ companyId: string; videoId: string }>;
}) {
  const { companyId: raw, videoId: rawVideo } = await params;
  const videoId = Number(rawVideo);

  const { companyId, user, companyName } = await openAdminAnalytics(
    raw,
    `/admin/companies/${raw}/analytics/videos/${rawVideo}`,
  );

  if (!Number.isInteger(videoId) || videoId <= 0) notFound();

  const initial = await loadInitialVideo(companyId, videoId);

  if (initial.notFound) notFound();

  return (
    <AdminAnalyticsChrome
      user={user}
      companyId={companyId}
      companyName={companyName}
      crumb="Ролик"
    >
      <VideoClient companyId={companyId} videoId={videoId} initial={initial} />
    </AdminAnalyticsChrome>
  );
}
