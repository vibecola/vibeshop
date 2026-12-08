import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { CompanyCrumbs } from "@/components/admin/CompanyCrumbs";
import { ServiceEditorLoader } from "@/components/company-services/ServiceEditorLoader";
import { requireAdminUser } from "@/lib/session";

/** Услуга компании глазами админа — /admin/companies/{id}/services/{serviceId}. */

export const metadata: Metadata = {
  title: "Услуга компании — Панель администратора",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminServicePage({
  params,
}: {
  params: Promise<{ companyId: string; serviceId: string }>;
}) {
  const { companyId, serviceId } = await params;
  if (!/^\d+$/.test(companyId) || !/^\d+$/.test(serviceId)) notFound();

  const { user } = await requireAdminUser(
    `/admin/companies/${companyId}/services/${serviceId}`,
  );
  const id = Number(companyId);

  return (
    <AdminShell user={user} current="/admin/companies">
      <ServiceEditorLoader
        scope={id}
        serviceId={Number(serviceId)}
        breadcrumbs={<CompanyCrumbs companyId={id} current="Услуги" />}
      />
    </AdminShell>
  );
}
