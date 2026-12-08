import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { SynonymsClient } from "./SynonymsClient";

/**
 * Синонимы поиска — /admin/typesense/synonyms.
 *
 * Синоним учит поиск, что «софа» и «диван» это одно и то же. В отличие от
 * стоп-слов, синонимы принадлежат коллекции: у товаров свой словарь, у
 * специалистов свой, и общего у них нет.
 *
 * Гейт обязателен: другой проверки перед страницей нет, nginx отдаёт путь
 * прямо сюда.
 *
 * Данные грузятся в браузере: коллекцию выбирают прямо на экране, и первый кадр
 * с сервера пришлось бы делать для одной из десяти.
 */

export const metadata: Metadata = {
  title: "Синонимы Typesense — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminTypesenseSynonymsPage() {
  const { user } = await requireAdminUser("/admin/typesense/synonyms");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/typesense/synonyms">
        <SynonymsClient />
      </AdminShell>
    </UiProviders>
  );
}
