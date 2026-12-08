import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { CatalogAttributesClient } from "./CatalogAttributesClient";

/**
 * Характеристики категорий — /admin/catalog-attributes.
 *
 * Какие характеристики нужны товарам каждой категории для хорошего поиска и
 * какого они типа. Весь справочник целиком — соседний `/admin/attributes`.
 *
 * Разбор решений — `services/api-server/docs/plans/2026-09-11-category-attributes-screen-v2-design.md`.
 */

export const metadata: Metadata = {
  title: "Характеристики категорий — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCatalogAttributesPage() {
  const { user } = await requireAdminUser("/admin/catalog-attributes");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/catalog-attributes">
        <CatalogAttributesClient />
      </AdminShell>
    </UiProviders>
  );
}
