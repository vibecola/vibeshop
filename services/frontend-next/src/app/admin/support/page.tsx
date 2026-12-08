import type { Metadata } from "next";

import { AdminShell } from "@/components/admin/AdminShell";
import { requireAdminUser } from "@/lib/session";

import { AdminSupportClient } from "./AdminSupportClient";

/**
 * Очередь техподдержки — порт templates/admin/support.html и
 * admin_static/js/admin-support.js.
 *
 * `adminId` уезжает в клиент пропом, а не спрашивается там заново: от него
 * зависит вся раскладка экрана — своё обращение или чужое, есть композер или
 * кнопка «принять», можно ли править заметку. Спросив его из браузера, мы
 * рисовали бы первый кадр в состоянии «обращение не моё» и переключали его
 * после ответа.
 *
 * Правами это не является: сервер проверяет исполнителя сам
 * (`_require_assignee`), и подставленный чужой id не даст ответить в чужом
 * обращении — только нарисует кнопку, которая вернёт 403.
 */

export const metadata: Metadata = {
  title: "Тех. поддержка — Админ-панель",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function AdminSupportPage() {
  const { user } = await requireAdminUser("/admin/support");

  return (
    <AdminShell user={user} current="/admin/support">
      <AdminSupportClient adminId={user.id} />
    </AdminShell>
  );
}
