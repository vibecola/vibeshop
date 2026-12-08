import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { requireAdminUser } from "@/lib/session";

import { DiscountsAdminClient } from "./DiscountsAdminClient";

/**
 * Сводка промокодов БЛАГО — /admin/discounts.
 *
 * Отвечает на вопрос «у кого какой промокод», чтобы список «кто сколько даёт»
 * не вёлся в переписке: компания, процент, охват, флажок про акционные, срок,
 * кто поставил, и сколько заказов с промокодом пришло за 30 дней. Только
 * чтение: строка ведёт на экран скидки компании, где её и правят.
 *
 * Данные грузятся в браузере: отбор и поиск переключают постоянно, и первый
 * такой запрос на сервере встал бы перед TTFB ради страницы, которую тут же
 * перезапросят. Та же причина, что у обращений из приложения.
 */

export const metadata: Metadata = {
  title: "Промокод БЛАГО — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminDiscountsPage() {
  const { user } = await requireAdminUser("/admin/discounts");

  return (
    <AdminShell user={user} current="/admin/discounts">
      <DiscountsAdminClient />
    </AdminShell>
  );
}
