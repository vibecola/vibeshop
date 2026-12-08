import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { loadInitialVideo } from "@/lib/analytics.server";
import { requireCompanyUser } from "@/lib/session";
import { VideoClient } from "./VideoClient";

export const metadata: Metadata = {
  title: "Аналитика ролика",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function VideoAnalyticsPage({
  params,
}: {
  params: Promise<{ videoId: string }>;
}) {
  const { videoId: raw } = await params;
  const videoId = Number(raw);

  const { user, company, emailStatus, offline } = await requireCompanyUser(`/analytics/videos/${raw}`);

  const companyId = company?.id ?? null;

  if (!Number.isInteger(videoId) || videoId <= 0 || !companyId) {
    notFound();
  }

  const initial = await loadInitialVideo(companyId, videoId);

  // Чужой или удалённый ролик — 404, а не «сервис недоступен»: повторять там
  // нечего. Лежащая аналитика приходит отдельным статусом и рисует свой экран.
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
      <VideoClient companyId={companyId} videoId={videoId} initial={initial} />
    </CabinetShell>
  );
}
