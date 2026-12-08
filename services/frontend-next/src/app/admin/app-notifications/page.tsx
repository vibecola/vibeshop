import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { requireAdminUser } from "@/lib/session";

import { NotificationsClient } from "./NotificationsClient";

const PATH = "/admin/app-notifications";

export const metadata: Metadata = {
  title: "Уведомления приложения — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminAppNotificationsPage() {
  const { user } = await requireAdminUser(PATH);

  return (
    <AdminShell user={user} current={PATH}>
      <NotificationsClient />
    </AdminShell>
  );
}
