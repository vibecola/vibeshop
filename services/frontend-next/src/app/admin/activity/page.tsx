import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { ActivityClient } from "./ActivityClient";

/**
 * Журнал действий — /admin/activity.
 *
 * Предшественницы на половине FastAPI нет: запись в `mydb.activity_events` шла с
 * миграции 143, но смотреть собранное можно было только запросом в базу руками.
 *
 * Гейт обязателен: журнал показывает, кто что делал с чужими профилями, и
 * каркас страницы не должен появляться у гостя, даже если ручки всё равно
 * админские.
 *
 * Содержимое грузится в браузере: фильтры переключают постоянно, и первый такой
 * поход на сервере встал бы перед TTFB ради страницы, которую тут же
 * перезапросят. Та же причина, что у /admin/app-feedback.
 *
 * `Suspense` вокруг клиента обязателен: он читает `useSearchParams`, а без
 * границы ожидания такая страница на сборке уезжает в полностью клиентский
 * рендер.
 */

export const metadata: Metadata = {
  title: "Журнал действий — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminActivityPage() {
  const { user } = await requireAdminUser("/admin/activity");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/activity">
        <Suspense fallback={null}>
          <ActivityClient />
        </Suspense>
      </AdminShell>
    </UiProviders>
  );
}
