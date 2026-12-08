import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { SPECIALIST_ARTICLES_SCOPE } from "@/lib/articles-scope";
import { requireSpecialistUser } from "@/lib/session";

import { ArticleEditor } from "../../editor/ArticleEditor";

/**
 * Правка статьи.
 *
 * Сама статья грузится из браузера: ручка `/api/articles/me/{id}` и так
 * закрыта авторизацией, а сервер отдал бы её только затем, чтобы редактор тут
 * же перезапросил её после первой правки.
 *
 * Нечисловой сегмент — сразу 404: адрес `/expert/articles/abc/edit` в nginx не
 * попадает сюда вовсе (локация перечисляет только цифры), но роутер Next о том
 * не знает, и без проверки экран ушёл бы в загрузку ради заведомого отказа.
 */

export const metadata: Metadata = {
  title: "Редактирование статьи — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function EditArticlePage({
  params,
}: {
  params: Promise<{ articleId: string }>;
}) {
  const { articleId } = await params;
  if (!/^\d+$/.test(articleId)) notFound();

  const { user, specialist, emailStatus, offline } = await requireSpecialistUser(
    `/expert/articles/${articleId}/edit`,
  );

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/articles"
      emailStatus={emailStatus}
      offline={offline}
      editor
    >
      <ArticleEditor
        scope={SPECIALIST_ARTICLES_SCOPE}
        initialId={Number(articleId)}
        authorName={specialist?.full_name ?? ""}
      />
    </ExpertShell>
  );
}
