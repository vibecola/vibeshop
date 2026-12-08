import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ArticleEditor } from "@/app/expert/articles/editor/ArticleEditor";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { ADMIN_ARTICLES_SCOPE } from "@/lib/articles-scope";
import { requireAdminUser } from "@/lib/session";

/**
 * Правка любой статьи площадки: и Благоустрой, и специалиста.
 *
 * Сама статья грузится из браузера ручкой `/api/admin/articles/{id}`: она и
 * так закрыта авторизацией, а сервер отдал бы её только затем, чтобы редактор
 * тут же перезапросил её после первой правки. Оттуда же приезжает имя автора:
 * у статьи Благоустрой оно своё поле, а не имя из профиля. У статьи
 * специалиста поля автора нет, и редактор решает это по `created_by_admin`.
 *
 * Нечисловой сегмент — сразу 404: адрес `/admin/articles/abc/edit` в nginx не
 * попадает сюда вовсе (локация перечисляет только цифры), но роутер Next о том
 * не знает, и без проверки экран ушёл бы в загрузку ради заведомого отказа.
 *
 * Ручка отдаёт статью по номеру и не смотрит на `created_by_admin`, и теперь
 * это не дыра, а раздел: админ правит статьи специалистов намеренно, список
 * ведёт сюда из вкладки «Все статьи».
 */

export const metadata: Metadata = {
  title: "Редактирование статьи — Панель администратора",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminEditArticlePage({
  params,
}: {
  params: Promise<{ articleId: string }>;
}) {
  const { articleId } = await params;
  if (!/^\d+$/.test(articleId)) notFound();

  const { user } = await requireAdminUser(`/admin/articles/${articleId}/edit`);

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/articles">
        <ArticleEditor
          scope={ADMIN_ARTICLES_SCOPE}
          initialId={Number(articleId)}
          authorName=""
        />
      </AdminShell>
    </UiProviders>
  );
}
