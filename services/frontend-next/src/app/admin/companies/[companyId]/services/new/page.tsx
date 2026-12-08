import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { CompanyCrumbs } from "@/components/admin/CompanyCrumbs";
import { ServiceEditorLoader } from "@/components/company-services/ServiceEditorLoader";
import { requireAdminUser } from "@/lib/session";

/** Новая услуга компании глазами админа — /admin/companies/{id}/services/new. */

export const metadata: Metadata = {
  title: "Новая услуга — Панель администратора",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminNewServicePage({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId } = await params;
  if (!/^\d+$/.test(companyId)) notFound();

  const { user } = await requireAdminUser(`/admin/companies/${companyId}/services/new`);
  const id = Number(companyId);

  return (
    <AdminShell user={user} current="/admin/companies">
      <ServiceEditorLoader
        scope={id}
        serviceId={null}
        breadcrumbs={<CompanyCrumbs companyId={id} current="Услуги" />}
      />
    </AdminShell>
  );
}
