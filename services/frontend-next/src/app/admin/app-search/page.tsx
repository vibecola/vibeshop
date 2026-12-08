import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { requireAdminUser } from "@/lib/session";

import { AppSearchClient } from "./AppSearchClient";

/**
 * Поиск в приложении — /admin/app-search.
 *
 * Экран поиска приложения глазами админа: вкладки «Все», «Товары»,
 * «Компании», «Специалисты», «Проекты». Ходит в ту же ручку, что приложение, —
 * `POST /api/search`: товары с чередованием компаний, компании по названию и
 * по тому, что продают. Песочница Typesense этого не покажет, она спрашивает пресет
 * без серверной раскладки.
 *
 * Ручка публичная, закрыт только служебный экран. Всё грузится в браузере:
 * запрос меняют на каждую букву, и дозагрузка тоже клиентская.
 */

export const metadata: Metadata = {
  title: "Поиск в приложении — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminAppSearchPage() {
  const { user } = await requireAdminUser("/admin/app-search");

  return (
    <AdminShell user={user} current="/admin/app-search">
      <AppSearchClient />
    </AdminShell>
  );
}
