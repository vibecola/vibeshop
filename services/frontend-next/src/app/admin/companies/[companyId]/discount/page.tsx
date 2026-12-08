import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { DiscountsClient } from "@/app/discounts/DiscountsClient";
import { AdminShell } from "@/components/admin/AdminShell";
import { CompanyCrumbs } from "@/components/admin/CompanyCrumbs";
import { requireAdminUser } from "@/lib/session";

/**
 * Промокод БЛАГО одной компании глазами админа — /admin/companies/{id}/discount.
 *
 * Тот же экран, что компания открывает у себя на `/discounts`: купон, размер
 * и срок, разделы и товары. Отличаются адрес ручек
 * (`/api/admin/companies/{id}/discount`) и ключ поиска товаров, и то и другое
 * экран выводит из `companyId`. Правила у сервера одни: админ ставит скидку
 * за компанию теми же проверками, а в журнал она ложится в историю компании.
 *
 * Сюда ведёт строка сводки `/admin/discounts` и раздел «Промокод» в
 * карточке компании.
 */

export const metadata: Metadata = {
  title: "Промокод компании — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCompanyDiscountPage({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId } = await params;
  if (!/^\d+$/.test(companyId)) notFound();

  const { user } = await requireAdminUser(`/admin/companies/${companyId}/discount`);
  const id = Number(companyId);

  return (
    <AdminShell user={user} current="/admin/companies">
      <DiscountsClient
        companyId={id}
        breadcrumbs={<CompanyCrumbs key="crumbs" companyId={id} current="Промокод" />}
      />
    </AdminShell>
  );
}
