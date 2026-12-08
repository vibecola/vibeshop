import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { ContentGapExportButton } from "@/components/admin/ContentGapExportButton";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { SpecialistsClient } from "./SpecialistsClient";
import Link from "next/link";

/**
 * Список специалистов в админке — порт templates/admin/specialists.html.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и admin-guard.js на
 * половине FastAPI запрос уже не видит.
 *
 * Список грузится в браузере: он идёт в Typesense по временному админскому
 * ключу, и тащить этот поход на сервер значило бы поставить его перед TTFB
 * ради данных, которые перезапрашиваются на каждый фильтр. Ровно так же устроен
 * список компаний.
 */

export const metadata: Metadata = {
  title: "Специалисты — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminSpecialistsPage() {
  const { user } = await requireAdminUser("/admin/specialists");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/specialists">
        <AdminPage
          width="full"
          title="Специалисты"
          description="Профили дизайнеров, архитекторов и мастеров"
          actions={
            <div className="flex flex-wrap gap-2">
              <ContentGapExportButton />
              <Link prefetch={false}
                href="/admin/specialists/priority"
                className="inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-xl bg-primary px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-primary-dark"
              >
                <span className="material-symbols-outlined text-[19px]">hotel_class</span>
                Настроить приоритет
              </Link>
            </div>
          }
        >
          <SpecialistsClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
