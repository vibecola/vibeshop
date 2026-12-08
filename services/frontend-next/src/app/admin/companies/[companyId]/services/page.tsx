import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { CompanyCrumbs } from "@/components/admin/CompanyCrumbs";
import { ServicesList } from "@/components/company-services/ServicesList";
import { requireAdminUser } from "@/lib/session";

/**
 * Услуги одной компании глазами админа — /admin/companies/{id}/services.
 * Тот же список, что компания открывает у себя на /services, только про
 * чужую компанию: адрес ручек и страниц задаёт `scope`, как у профиля.
 */

export const metadata: Metadata = {
  title: "Услуги компании — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCompanyServicesPage({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId } = await params;
  if (!/^\d+$/.test(companyId)) notFound();

  const { user } = await requireAdminUser(`/admin/companies/${companyId}/services`);
  const id = Number(companyId);

  return (
    <AdminShell user={user} current="/admin/companies">
      <ServicesList
        scope={id}
        title="Услуги компании"
        intro="Выезд дизайнера, замер, монтаж, ремонт: то, что компания предлагает помимо товаров."
        breadcrumbs={<CompanyCrumbs companyId={id} current="Услуги" />}
      />
    </AdminShell>
  );
}
