import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { requireSpecialistUser } from "@/lib/session";

import { ContentListClient } from "../ContentListClient";

/** Все ролики специалиста с числами. Про соседний `[videoId]` — см. статьи. */

export const metadata: Metadata = {
  title: "Ролики в цифрах — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertAnalyticsVideosPage() {
  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    "/expert/analytics/videos",
  );

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/analytics"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ContentListClient kind="videos" />
    </ExpertShell>
  );
}
