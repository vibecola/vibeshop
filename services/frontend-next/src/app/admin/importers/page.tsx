import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { ImportersClient } from "./ImportersClient";

/**
 * Парсеры компаний — /admin/importers.
 *
 * Раздел про всех сразу, поэтому он и отдельный: назначить компании парсер
 * можно было и раньше (ручки `/import/admin/companies/{id}/...` в api-server
 * живут с миграции 019), а вот спросить «у кого какой» было негде — все
 * запросы идут от компании. Пока список настроенных компаний нигде не виден,
 * узнать про выданный кому-то `mtmltd` можно только открыв карточку и вспомнив,
 * что туда надо смотреть.
 *
 * Гейт обязателен: nginx отдаёт путь прямо сюда, admin-guard.js половины
 * FastAPI этот запрос уже не видит. Ручки под ним тоже админские, но каркас
 * страницы не должен показываться гостю ради 403 в первом же запросе.
 *
 * Данные грузятся в браузере: список меняется тут же, после каждого
 * назначения, и первый кадр с сервера всё равно был бы перезапрошен.
 */

export const metadata: Metadata = {
  title: "Парсеры компаний — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminImportersPage() {
  const { user } = await requireAdminUser("/admin/importers");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/importers">
        <ImportersClient />
      </AdminShell>
    </UiProviders>
  );
}
