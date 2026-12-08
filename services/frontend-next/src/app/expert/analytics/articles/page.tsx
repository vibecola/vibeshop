import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { requireSpecialistUser } from "@/lib/session";

import { ContentListClient } from "../ContentListClient";

/**
 * Все статьи специалиста с числами.
 *
 * Статический сегмент `articles` стоит рядом с динамическим `[articleId]` — так
 * же, как `projects` рядом с `[projectId]`. Next разрешает статический первым,
 * но в сборке об этом ничто не напоминает: после правки любого из двух
 * маршрутов оба адреса проверяются руками.
 */

export const metadata: Metadata = {
  title: "Статьи в цифрах — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertAnalyticsArticlesPage() {
  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    "/expert/analytics/articles",
  );

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/analytics"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ContentListClient kind="articles" />
    </ExpertShell>
  );
}
