import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { CompanyCrumbs } from "@/components/admin/CompanyCrumbs";
import { MappingQueue } from "@/components/catalog-import/MappingQueue";
import { UiProviders } from "@/components/ui/UiProviders";
import { adminImportScope } from "@/lib/catalog-import-scope";
import { requireAdminUser } from "@/lib/session";

/**
 * Очередь категорий компании глазами админа —
 * /admin/companies/{id}/catalog-import/mapping (NEC-544).
 *
 * Тот же экран, что у компании, и это здесь не удобство, а работа: половину
 * очереди компания разобрать не может — не знает нашего каталога, — и её
 * разбирает поддержка. Раньше для этого открывали
 * `/admin/companies/{id}/import-url` на половине FastAPI, где очередь была
 * вкладкой внутри экрана про ленты. Соседство неудачное: ленты и очередь
 * отвечают на разные вопросы, а вкладка делала вид, что на один.
 */

export const metadata: Metadata = {
  title: "Категории компании — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCompanyMappingPage({
  params,
}: {
  params: Promise<{ companyId: string }>;
}) {
  const { companyId } = await params;
  if (!/^\d+$/.test(companyId)) notFound();

  const { user } = await requireAdminUser(
    `/admin/companies/${companyId}/catalog-import/mapping`,
  );
  const id = Number(companyId);

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/companies">
        <MappingQueue
          scope={adminImportScope(id)}
          breadcrumbs={<CompanyCrumbs key="crumbs" companyId={id} current="Куда положить товары" />}
          intro="В выгрузке компании товары разложены по её папкам. Каждой надо назначить полку нашего каталога: до этого товары на витрину не попадают."
        />
      </AdminShell>
    </UiProviders>
  );
}
