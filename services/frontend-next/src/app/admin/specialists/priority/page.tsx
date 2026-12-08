import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { PriorityIntro } from "@/components/admin/PriorityIntro";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { SpecialistPriorityClient } from "./SpecialistPriorityClient";

/**
 * Приоритет специалистов — порт templates/admin/specialist_priority.html.
 *
 * Страница отвечает за гейт, заголовок и вводную карточку. Очередь и поиск —
 * общий экран с приоритетом компаний, вкладки ролей — рядом в клиенте.
 */

export const metadata: Metadata = {
  title: "Приоритет специалистов — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminSpecialistPriorityPage() {
  const { user } = await requireAdminUser("/admin/specialists/priority");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/specialists/priority">
        <AdminPage
          title="Приоритет специалистов"
          description="Кто показывается первым в выдаче приложения"
          actions={
            // Уход с несохранённым порядком спрашивает `useUnsavedGuard` доски
            // перехватом клика, какой бы ни была ссылка.
            <a
              href="/admin/specialists"
              className="inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-xl border border-gray-200 bg-white px-3.5 py-2.5 text-sm font-semibold text-gray-700 transition-colors hover:bg-gray-50"
            >
              <span className="material-symbols-outlined text-lg">arrow_back</span>К
              специалистам
            </a>
          }
        >
          <PriorityIntro
            frameClass="border-blue-100 bg-blue-50/50"
            iconClass="bg-primary"
            icon="auto_awesome"
            title="Как работает приоритет"
          >
            В выдачу с приоритетом попадают только добавленные сюда специалисты.
            Эксперты и мастера настраиваются и сохраняются отдельно друг от друга.
          </PriorityIntro>

          <SpecialistPriorityClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
