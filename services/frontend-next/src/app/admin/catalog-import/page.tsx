import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { CompanyGateClient } from "./CompanyGateClient";

/**
 * Импорт каталога в админке — развилка, а не сам импорт.
 *
 * Экрана импорта здесь больше нет: с NEC-544 админ и компания смотрят на один
 * и тот же пульт по адресу `/admin/companies/{id}/catalog-import`, и второй
 * его экземпляр на `/admin/catalog-import` означал бы ровно то расхождение, из
 * -за которого админская версия год показывала задания без источников и без
 * очереди категорий. Разбор — `notes/admin-screens.md`.
 *
 * Остаётся вопрос, на который старый экран отвечал полем ввода: чей каталог
 * открыть. Ссылка из меню ведёт сюда, а отсюда — в карточку компании.
 */

export const metadata: Metadata = {
  title: "Импорт каталога — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminCatalogImportPage() {
  const { user } = await requireAdminUser("/admin/catalog-import");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/catalog-import">
        <AdminPage
          title="Импорт каталога"
          description="Выберите компанию, чей каталог загружаете"
        >
          <CompanyGateClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
