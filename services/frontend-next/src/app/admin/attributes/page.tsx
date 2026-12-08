import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { AttributesClient } from "./AttributesClient";

/**
 * Справочник характеристик — /admin/attributes.
 *
 * Порт `templates/admin/attributes.html` вместе с инлайновым скриптом оттуда.
 *
 * Это не то же самое, что `/admin/catalog-attributes`. Здесь весь справочник
 * целиком и вопрос «что у нас вообще заведено»; там дерево и вопрос «что нужно
 * вот на этой полке». Общая часть у них одна и лежит в
 * `lib/catalog-attributes.ts`.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и `admin-guard.js` на
 * половине FastAPI запроса уже не видит.
 */

export const metadata: Metadata = {
  title: "Характеристики — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminAttributesPage() {
  const { user } = await requireAdminUser("/admin/attributes");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/attributes">
        <AdminPage
          title="Характеристики"
          description="Весь справочник: вид значения, единица и участие в фильтрах"
        >
          <AttributesClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
