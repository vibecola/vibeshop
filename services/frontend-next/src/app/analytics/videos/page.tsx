import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { loadInitialVideos } from "@/lib/analytics.server";
import { requireCompanyUser } from "@/lib/session";
import { VideosClient } from "./VideosClient";

export const metadata: Metadata = {
  title: "Аналитика роликов",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function VideosAnalyticsPage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/analytics/videos");

  const companyId = company?.id ?? null;

  // Без профиля компании ручкам нечего проверять — владение считается по
  // company_id, и варианта «моя компания» у них нет.
  if (!companyId) notFound();

  const { videos, failed } = await loadInitialVideos(companyId);

  return (
    <CabinetShell
      user={user}
      company={company}
      emailStatus={emailStatus}
      offline={offline}
      current="/analytics"
    >
      <VideosClient
        companyId={companyId}
        initial={{ items: videos?.items ?? [], failed }}
      />
    </CabinetShell>
  );
}
