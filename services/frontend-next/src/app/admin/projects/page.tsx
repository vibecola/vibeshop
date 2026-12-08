import type { Metadata } from "next";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { ProjectsClient } from "./ProjectsClient";

/**
 * Все проекты площадки — порт templates/admin/all_projects.html и
 * admin_static/js/admin-all-projects.js.
 *
 * Не тот же список, что в кабинете специалиста, хотя коллекция одна: там
 * человек листает свои работы своим ключом и правит их на месте, здесь админ
 * видит работы всех сразу и уходит править их на страницу проекта. Разбор — в
 * `src/lib/admin-projects.ts`.
 *
 * Сборные интерьеры сюда не попадают: они лежат в той же коллекции, но с
 * `is_idea:true` и своим экраном `/admin/interiors`.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и admin-guard.js на
 * половине FastAPI запрос уже не видит. Список грузится в браузере: он идёт в
 * Typesense по временному админскому ключу и перезапрашивается на каждый
 * фильтр.
 */

export const metadata: Metadata = {
  title: "Все проекты — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminProjectsPage() {
  const { user } = await requireAdminUser("/admin/projects");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/projects">
        <AdminPage title="Все проекты" description="Проекты всех специалистов">
          <ProjectsClient />
        </AdminPage>
      </AdminShell>
    </UiProviders>
  );
}
