import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { FeedbackClient } from "./FeedbackClient";

/**
 * Обращения из мобильного приложения — /admin/app-feedback.
 *
 * Страницы-предшественницы на половине FastAPI нет: форму «сообщить о проблеме»
 * и её приём завели сразу здесь, а смотреть собранное можно было только письмом
 * админам (`send_admin_app_feedback` в api-server) и запросом руками.
 *
 * Гейт обязателен: nginx отдаёт этот путь прямо сюда, и admin-guard.js половины
 * FastAPI запрос уже не видит. Ручки списка тоже админские, но каркас страницы
 * не должен показываться гостю, чтобы тот получил 403 в первом же запросе.
 *
 * Содержимое грузится в браузере: фильтр «новые / решённые / все» переключают
 * постоянно, и первый такой поход на сервере встал бы перед TTFB ради страницы,
 * которую тут же перезапросят.
 */

export const metadata: Metadata = {
  title: "Обращения из приложения — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminAppFeedbackPage() {
  const { user } = await requireAdminUser("/admin/app-feedback");

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/app-feedback">
        <FeedbackClient />
      </AdminShell>
    </UiProviders>
  );
}
