import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { ReindexClient } from "./ReindexClient";

/**
 * Переиндексация Typesense — /admin/typesense/reindex.
 *
 * Ручки (`/api/admin/typesense/reindex*`, `/api/admin/typesense/setup-collections`)
 * живут в api-server давно, а вызывали их curl'ом из консоли. Значит помнить
 * список коллекций наизусть должен был человек, а «переиндексировать всё»
 * до этой правки вообще отвечало 500: в моделях числилась коллекция `orders`,
 * функции для которой нет.
 *
 * Гейт обязателен: nginx отдаёт путь прямо сюда, admin-guard.js половины на
 * FastAPI этот запрос уже не видит.
 *
 * Данные грузятся в браузере: страница показывает ход работы, который меняется
 * каждые пару секунд, и первый кадр с сервера устарел бы раньше, чем доехал.
 */

export const metadata: Metadata = {
  title: "Переиндексация Typesense — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminTypesenseReindexPage() {
  const { user } = await requireAdminUser("/admin/typesense/reindex");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/typesense/reindex">
        <ReindexClient />
      </AdminShell>
    </UiProviders>
  );
}
