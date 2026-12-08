import type { Metadata } from "next";

import { ArticleEditor } from "@/app/expert/articles/editor/ArticleEditor";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { ADMIN_ARTICLES_SCOPE } from "@/lib/articles-scope";
import { requireAdminUser } from "@/lib/session";

/**
 * Новая статья редакции.
 *
 * Данных для первого кадра нет вовсе: черновик заводится на сервере при первой
 * правке. У редакции к этому добавляется условие — сперва имя автора: ручка
 * `POST /api/admin/articles` требует `author_name` непустым, и до него на
 * сервер не уходит ничего. Об этом говорит подпись под полем в редакторе.
 *
 * Имя автора пустое, а не подставленное из учётной записи. В оригинале оно
 * подставлялось из `full_name` пользователя, но у администратора такого поля
 * нет вовсе (`UserResponse` в api-server: только `username`), то есть ветка
 * никогда не срабатывала. Подставлять сюда логин администратора нельзя: это
 * имя увидит читатель статьи.
 */

export const metadata: Metadata = {
  title: "Новая статья — Панель администратора",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminNewArticlePage() {
  const { user } = await requireAdminUser("/admin/articles/new");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/articles">
        <ArticleEditor scope={ADMIN_ARTICLES_SCOPE} initialId={null} authorName="" />
      </AdminShell>
    </UiProviders>
  );
}
