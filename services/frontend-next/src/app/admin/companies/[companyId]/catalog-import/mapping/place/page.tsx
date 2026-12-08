import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { CompanyCrumbs } from "@/components/admin/CompanyCrumbs";
import { PlacementBoard } from "@/components/catalog-import/PlacementBoard";
import { UiProviders } from "@/components/ui/UiProviders";
import { adminImportScope } from "@/lib/catalog-import-scope";
import { requireAdminUser } from "@/lib/session";

/** Тот же экран раскладки глазами админа: половину папок разбирает поддержка. */

export const metadata: Metadata = {
  title: "Разложить по полкам — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminPlacementPage({
  params,
  searchParams,
}: {
  params: Promise<{ companyId: string }>;
  searchParams: Promise<{ folder?: string }>;
}) {
  const { companyId } = await params;
  if (!/^\d+$/.test(companyId)) notFound();
  const { folder } = await searchParams;
  if (!folder) redirect(`/admin/companies/${companyId}/catalog-import/mapping`);

  const { user } = await requireAdminUser(`/admin/companies/${companyId}/catalog-import/mapping`);
  const id = Number(companyId);

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/companies">
        <PlacementBoard
          scope={adminImportScope(id)}
          folder={folder}
          breadcrumbs={<CompanyCrumbs key="crumbs" companyId={id} current="Разложить по полкам" />}
        />
      </AdminShell>
    </UiProviders>
  );
}
