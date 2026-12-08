import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { ResidentialComplexesClient } from "./ResidentialComplexesClient";

/**
 * Жилые комплексы — /admin/residential-complexes («паутина», этап 0).
 *
 * Справочник для поля «Жилой комплекс» в проекте и для подборок сайта «дизайн
 * квартир в ЖК …». Специалист выбирает ЖК только отсюда: свободный текст дал
 * бы «Левобережье» и «ЖК Левобережье» двумя подборками.
 */

export const metadata: Metadata = {
  title: "Жилые комплексы — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminResidentialComplexesPage() {
  const { user } = await requireAdminUser("/admin/residential-complexes");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/residential-complexes">
        <ResidentialComplexesClient />
      </AdminShell>
    </UiProviders>
  );
}
