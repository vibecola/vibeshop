import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { AdminShell } from "@/components/admin/AdminShell";
import { UiProviders } from "@/components/ui/UiProviders";
import { requireAdminUser } from "@/lib/session";

import { SpecialistProfileClient } from "./SpecialistProfileClient";

/**
 * Профиль специалиста в админке — порт templates/admin/edit_specialist.html и
 * admin_static/js/admin-edit-specialist.js.
 *
 * Форма общая с кабинетом (`src/components/expert-profile/`), различие —
 * область ручек (`SpecialistScope`) и блоки вокруг: роль, верификация,
 * учётная запись и удаление. Ровно так же устроен профиль компании, и по той
 * же причине: экран один, а открывают его двое.
 *
 * Данные грузятся в браузере, а не здесь. Гейт получает пользователя, а форме
 * нужна полная карточка со всеми списками; отдать её со страницы значило бы
 * держать два источника правды об одной карточке.
 *
 * Нечисловой id отсекается сразу: специалиста с таким номером быть не может,
 * и страница отвечает 404, не спрашивая api-server. Сегмент `/edit` в адресе
 * оставлен от оригинала: на него ссылаются список специалистов, закладки и
 * письма, а `/admin/specialists/{id}` переадресует сюда же.
 */

export const metadata: Metadata = {
  title: "Профиль специалиста — Панель администратора",
  robots: { index: false, follow: false },
};

export default async function AdminSpecialistEditPage({
  params,
}: {
  params: Promise<{ specialistId: string }>;
}) {
  const { specialistId } = await params;
  if (!/^\d+$/.test(specialistId)) notFound();

  const { user } = await requireAdminUser(`/admin/specialists/${specialistId}/edit`);

  return (
    <UiProviders>
      <AdminShell user={user} current="/admin/specialists">
        <SpecialistProfileClient specialistId={Number(specialistId)} />
      </AdminShell>
    </UiProviders>
  );
}
