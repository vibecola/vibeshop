import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { AppUsersClient } from "./AppUsersClient";

/**
 * Пользователи приложения — /admin/app-users.
 *
 * Аккаунты мобильного приложения: поиск, баланс, генерации и начисление
 * генераций сотрудникам, чтобы те не платили за свою же проверку. До экрана
 * баланс ставили curl'ом с прод-хоста.
 *
 * Гейт обязателен: nginx отдаёт путь прямо сюда, и гость не должен увидеть даже
 * каркас. Данные грузятся в браузере — поиск и переключение аккаунта дёргают их
 * постоянно.
 */

export const metadata: Metadata = {
  title: "Пользователи — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminAppUsersPage() {
  const { user } = await requireAdminUser("/admin/app-users");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/app-users">
        <AppUsersClient />
      </AdminShell>
    </UiProviders>
  );
}
