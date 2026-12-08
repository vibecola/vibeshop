import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { SearchClient } from "./SearchClient";

/**
 * Песочница поиска — /admin/typesense/search.
 *
 * Экран отвечает на вопрос «что именно вернёт Typesense вот на этот запрос с
 * вот этим пресетом». Нужен он ровно тогда, когда на сайте что-то ищется не
 * так, а причина может быть и в пресете, и в синонимах, и в самих документах.
 *
 * Гейт обязателен: другой проверки перед страницей нет, nginx отдаёт путь
 * прямо сюда.
 *
 * `?preset=` приезжает пропом с сервера, а не читается хуком в браузере: из
 * списка пресетов сюда переходят кнопкой «попробовать», и пресет обязан быть
 * выбран в первом же кадре.
 */

export const metadata: Metadata = {
  title: "Песочница поиска Typesense — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminTypesenseSearchPage({
  searchParams,
}: {
  searchParams: Promise<{ preset?: string }>;
}) {
  const { user } = await requireAdminUser("/admin/typesense/search");
  const { preset } = await searchParams;

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/typesense/search">
        <SearchClient initialPreset={preset ?? ""} />
      </AdminShell>
    </UiProviders>
  );
}
