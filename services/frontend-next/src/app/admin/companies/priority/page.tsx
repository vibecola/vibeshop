import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { PriorityIntro } from "@/components/admin/PriorityIntro";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { CompanyPriorityClient } from "./CompanyPriorityClient";

/**
 * Кураторский приоритет компаний — порт templates/admin/company_priority.html.
 *
 * Страница отвечает за гейт, заголовок и вводную карточку; всё остальное —
 * общий с приоритетом специалистов экран. Почему он общий, написано в
 * `lib/admin-priority.ts`.
 */

export const metadata: Metadata = {
  title: "Приоритет компаний — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCompanyPriorityPage() {
  const { user } = await requireAdminUser("/admin/companies/priority");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/companies/priority">
        <AdminPage
          title="Приоритет компаний"
          description="Порядок компаний в выдаче приложения"
          actions={
            // Уход с несохранённым порядком спрашивает `useUnsavedGuard` доски
            // перехватом клика, какой бы ни была ссылка.
            <a
              href="/admin/companies"
              className="inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-xl border border-gray-200 bg-white px-3.5 py-2.5 text-sm font-semibold text-gray-700 transition-colors hover:bg-gray-50"
            >
              <span className="material-symbols-outlined text-lg">arrow_back</span>К компаниям
            </a>
          }
        >
          <PriorityIntro
            frameClass="border-indigo-100 bg-indigo-50/50"
            iconClass="bg-indigo-600"
            icon="hotel_class"
            title="Как работает приоритет"
          >
            В выдачу с приоритетом попадают только добавленные сюда компании.
            Первая в списке показывается выше остальных. Порядок можно менять в
            любой момент.
          </PriorityIntro>

          <CompanyPriorityClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
