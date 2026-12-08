import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { SPECIALIST_ARTICLES_SCOPE } from "@/lib/articles-scope";
import { requireSpecialistUser } from "@/lib/session";

import { ArticleEditor } from "../editor/ArticleEditor";

/**
 * Новая статья.
 *
 * Данных для первого кадра нет вовсе: черновик заводится на сервере при первой
 * правке, а до неё редактор пуст. Гейт тот же, что у списка.
 */

export const metadata: Metadata = {
  title: "Новая статья — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function NewArticlePage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/articles/new");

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
        initialId={null}
        authorName={specialist?.full_name ?? ""}
      />
    </ExpertShell>
  );
}
