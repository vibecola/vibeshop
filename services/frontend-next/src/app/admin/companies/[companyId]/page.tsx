import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { SITE_ORIGIN } from "@/lib/env";
import { requireAdminUser } from "@/lib/session";

import { CompanyProfileClient } from "./CompanyProfileClient";

/**
 * Профиль компании в админке — порт templates/admin/company_profile.html.
 *
 * Данные грузятся в браузере, а не здесь. Причина не в скорости: страница —
 * форма, которая всё равно живёт в состоянии клиента, а редактирование городов
 * и точек продаж ходит в API прямо по ходу дела. Отдать первый кадр с сервера
 * значило бы держать два источника правды об одной и той же карточке.
 *
 * Нечисловой id отсекается сразу: компании с таким номером быть не может, и
 * страница отвечает 404, не спрашивая api-server. `/admin/companies/priority`
 * сюда не попадает вовсе: статический сегмент у Next главнее динамического.
 */

export const metadata: Metadata = {
  title: "Профиль компании — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCompanyPage({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId } = await params;
  if (!/^\d+$/.test(companyId)) notFound();

  const { user } = await requireAdminUser(`/admin/companies/${companyId}`);

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/companies">
        <CompanyProfileClient companyId={Number(companyId)} siteOrigin={SITE_ORIGIN} />
      </AdminShell>
    </UiProviders>
  );
}
