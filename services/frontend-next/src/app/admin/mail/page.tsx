import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { MailAdminClient } from "./MailAdminClient";

/**
 * Почта — /admin/mail.
 *
 * Что стало с рассылками заявок за период (разослали → дошло → открыли → ответили) и
 * чья почта отвечает отказом. Только чтение.
 */

export const metadata: Metadata = {
  title: "Почта — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminMailPage() {
  const { user } = await requireAdminUser("/admin/mail");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/mail">
        <MailAdminClient />
      </AdminShell>
    </UiProviders>
  );
}
