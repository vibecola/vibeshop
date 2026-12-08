import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { requireSpecialistUser } from "@/lib/session";

import { ContentDetailClient } from "../../ContentDetailClient";

/** Аналитика одного ролика. Про 404 и чужие объекты — см. страницу статьи. */

export const metadata: Metadata = {
  title: "Аналитика ролика — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertAnalyticsVideoPage({
  params,
}: {
  params: Promise<{ videoId: string }>;
}) {
  const { videoId } = await params;
  const id = Number(videoId);
  if (!Number.isInteger(id) || id <= 0) notFound();

  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    `/expert/analytics/videos/${id}`,
  );

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/analytics"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ContentDetailClient kind="video" id={id} />
    </ExpertShell>
  );
}
