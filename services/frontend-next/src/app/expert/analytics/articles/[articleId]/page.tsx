import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { requireSpecialistUser } from "@/lib/session";

import { ContentDetailClient } from "../../ContentDetailClient";

/**
 * Аналитика одной статьи.
 *
 * Нечисловой сегмент отдаёт 404 здесь, а не уезжает в api-server: ошибка в
 * ссылке иначе выглядела бы как «отчёты недоступны». Чужая статья тоже 404, но
 * это решает сервер — он не подтверждает даже её существование.
 */

export const metadata: Metadata = {
  title: "Аналитика статьи — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertAnalyticsArticlePage({
  params,
}: {
  params: Promise<{ articleId: string }>;
}) {
  const { articleId } = await params;
  const id = Number(articleId);
  if (!Number.isInteger(id) || id <= 0) notFound();

  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    `/expert/analytics/articles/${id}`,
  );

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/analytics"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ContentDetailClient kind="article" id={id} />
    </ExpertShell>
  );
}
