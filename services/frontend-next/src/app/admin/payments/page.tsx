import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { PaymentsClient } from "./PaymentsClient";

/**
 * Платежи — /admin/payments.
 *
 * Раздел разбора спорных ситуаций с деньгами: лента пополнений и списаний,
 * карточка операции с ответом банка и книгой, автоматические проверки.
 *
 * Доступ двухступенчатый, и первый рубеж стоит здесь: `requireAdminUser`
 * уводит гостя на вход, не показывая ему даже каркас. Второй рубеж —
 * пин-код — живёт в клиенте: токен раздела выдаётся в обмен на пин и хранится
 * во вкладке, а не в куке, поэтому спросить его на сервере нечем.
 *
 * Страница целиком динамическая по существу: данные раздела нельзя было бы
 * запросить на сервере даже при желании — токена раздела у него нет.
 */

export const metadata: Metadata = {
  title: "Платежи — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminPaymentsPage() {
  const { user } = await requireAdminUser("/admin/payments");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/payments">
        <PaymentsClient />
      </AdminShell>
    </UiProviders>
  );
}
