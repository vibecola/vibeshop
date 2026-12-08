import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { DetailClient } from "../../DetailClient";

/**
 * Один ролик — /admin/content-analytics/videos/{id}.
 *
 * `views` у ролика это ДОСМОТРЫ, а не открытия карточки, поэтому удержание на
 * экране считается от запусков плеера. Подписи об этом живут в `DetailClient`.
 */

export const metadata: Metadata = {
  title: "Ролик — Аналитика контента",
  robots: { index: false, follow: false },
};

export default async function AdminVideoAnalyticsPage({
  params,
}: {
  params: Promise<{ videoId: string }>;
}) {
  const { videoId } = await params;
  const { user } = await requireAdminUser(`/admin/content-analytics/videos/${videoId}`);

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/content-analytics">
        <DetailClient kind="video" id={Number(videoId)} />
      </AdminShell>
    </UiProviders>
  );
}
