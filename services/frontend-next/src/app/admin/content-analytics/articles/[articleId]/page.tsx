import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { DetailClient } from "../../DetailClient";

/**
 * Одна статья — /admin/content-analytics/articles/{id}.
 *
 * Гейт тот же, что у списка: nginx отдаёт путь прямо сюда. Числа грузятся в
 * браузере — период переключают, и первый поход в аналитику на сервере встал бы
 * перед TTFB ради данных, которые тут же перезапросят.
 */

export const metadata: Metadata = {
  title: "Статья — Аналитика контента",
  robots: { index: false, follow: false },
};

export default async function AdminArticleAnalyticsPage({
  params,
}: {
  params: Promise<{ articleId: string }>;
}) {
  const { articleId } = await params;
  const { user } = await requireAdminUser(`/admin/content-analytics/articles/${articleId}`);

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/content-analytics">
        <DetailClient kind="article" id={Number(articleId)} />
      </AdminShell>
    </UiProviders>
  );
}
