import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { ProcurementAdminClient } from "./ProcurementAdminClient";

/**
 * Комплектация — /admin/procurement.
 *
 * Кто из дизайнеров уже создаёт заявки и какие компании отвечают на них. Раздел
 * только читает: заявку ведёт дизайнер, предложение — компания.
 *
 * `Suspense` нужен из-за `useSearchParams` внутри `useUrlQuery`.
 */

export const metadata: Metadata = {
  title: "Комплектация — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminProcurementPage() {
  const { user } = await requireAdminUser("/admin/procurement");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/procurement">
        <Suspense fallback={null}>
          <ProcurementAdminClient />
        </Suspense>
      </AdminShell>
    </UiProviders>
  );
}
