import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { PresetsClient } from "./PresetsClient";

/**
 * Пресеты поиска — /admin/typesense/presets.
 *
 * Пресет это именованный набор параметров поиска: по каким полям искать, с
 * какими весами, как сортировать. Клиенты (сайт и приложение) шлют в Typesense
 * имя пресета вместо десятка параметров, поэтому правка пресета меняет выдачу
 * сразу везде, без выкладки.
 *
 * Гейт обязателен: nginx отдаёт путь прямо сюда, и `admin-guard.js` половины на
 * FastAPI этот запрос уже не видит.
 *
 * Данные грузятся в браузере: список сравнивает базу с Typesense в момент
 * запроса, и первый кадр с сервера устарел бы ровно на время, за которое кто-то
 * успел нажать «синхронизировать».
 */

export const metadata: Metadata = {
  title: "Пресеты Typesense — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminTypesensePresetsPage() {
  const { user } = await requireAdminUser("/admin/typesense/presets");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/typesense/presets">
        <PresetsClient />
      </AdminShell>
    </UiProviders>
  );
}
