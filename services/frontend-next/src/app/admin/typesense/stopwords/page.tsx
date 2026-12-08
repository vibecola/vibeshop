import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { StopwordsClient } from "./StopwordsClient";

/**
 * Стоп-слова поиска — /admin/typesense/stopwords.
 *
 * Стоп-слово это слово, которое поиск выбрасывает из запроса: «ищу диван»
 * должен искать «диван». Наборы лежат в базе и уезжают в Typesense, и один
 * набор относится ко всем коллекциям сразу, а не к одной.
 *
 * Гейт обязателен: другой проверки перед страницей нет, nginx отдаёт путь
 * прямо сюда.
 *
 * Данные грузятся в браузере: список сравнивает базу с Typesense в момент
 * запроса, и снимок с сервера устарел бы к первому же нажатию.
 */

export const metadata: Metadata = {
  title: "Стоп-слова Typesense — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminTypesenseStopwordsPage() {
  const { user } = await requireAdminUser("/admin/typesense/stopwords");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/typesense/stopwords">
        <StopwordsClient />
      </AdminShell>
    </UiProviders>
  );
}
