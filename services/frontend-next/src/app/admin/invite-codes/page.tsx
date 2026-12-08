import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { InviteCodesClient } from "./InviteCodesClient";

/**
 * Инвайт-коды — /admin/invite-codes.
 *
 * Регистрация специалиста и компании закрыта: попасть внутрь можно только по
 * коду, который выдаёт админ. Экран отвечает на два вопроса: кому уже выдали и
 * какие коды ещё свободны.
 *
 * `AdminPage` рисуется внутри клиента, а не здесь: у страницы есть кнопка в
 * шапке, и она открывает шторку, то есть знает про состояние.
 *
 * Гейт обязателен: nginx отдаёт путь прямо сюда, admin-guard.js половины
 * FastAPI этот запрос уже не видит.
 */

export const metadata: Metadata = {
  title: "Инвайт-коды — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminInviteCodesPage() {
  const { user } = await requireAdminUser("/admin/invite-codes");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/invite-codes">
        <InviteCodesClient />
      </AdminShell>
    </UiProviders>
  );
}
