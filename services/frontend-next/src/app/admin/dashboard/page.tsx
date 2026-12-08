import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { DashboardClient } from "./DashboardClient";

/**
 * Дашборд админки — порт templates/admin/admin_dashboard.html.
 *
 * Первого кадра с сервера нет намеренно: оба запроса упираются в агрегаты по
 * таблице событий, а воронка ещё и зависит от периода, который человек меняет
 * прямо на экране. Поставить их перед TTFB значило бы держать пустой браузер
 * ради чисел, которые всё равно перезапросят.
 */

export const metadata: Metadata = {
  title: "Дашборд — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminDashboardPage() {
  const { user } = await requireAdminUser("/admin/dashboard");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/dashboard">
        <AdminPage title="Дашборд" description="Что ждёт ответа, регистрации и прохождение онбординга">
          <DashboardClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
