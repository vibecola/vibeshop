import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { ContentGapExportButton } from "@/components/admin/ContentGapExportButton";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { CompaniesClient } from "./CompaniesClient";
import Link from "next/link";

/**
 * Список компаний в админке — порт templates/admin/companies.html.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и admin-guard.js на
 * половине FastAPI запрос уже не видит. Проверку страница не выводит заново —
 * это `requireAdminUser`, тот же гейт, что у остальных страниц кабинета.
 *
 * Список грузится в браузере: он идёт в Typesense по временному админскому
 * ключу, и тащить этот поход на сервер значило бы поставить его перед TTFB
 * ради данных, которые перезапрашиваются на каждый фильтр.
 */

export const metadata: Metadata = {
  title: "Компании — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCompaniesPage() {
  const { user } = await requireAdminUser("/admin/companies");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/companies">
        <AdminPage
          width="full"
          title="Компании"
          description="Управление компаниями-поставщиками"
          actions={
            <div className="flex flex-wrap gap-2">
              <ContentGapExportButton />
              <Link prefetch={false}
                href="/admin/companies/priority"
                className="inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-xl bg-primary px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-primary-dark"
              >
                <span className="material-symbols-outlined text-[19px]">hotel_class</span>
                Настроить приоритет
              </Link>
            </div>
          }
        >
          <CompaniesClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
