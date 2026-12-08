import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { requireSpecialistUser } from "@/lib/session";

import { ExpertProfileClient } from "./ExpertProfileClient";

/**
 * Профиль специалиста — порт templates/experts/profile.html и
 * static/js/expert-profile.js.
 *
 * Гейт обязателен: nginx отдаёт /expert/profile прямо этому сервису, и
 * middleware protect_dashboard_html на половине FastAPI запрос уже не видит.
 * Своих правил страница не выводит — та же `requireSpecialistUser`, что у
 * портфолио и статей. Мастеру этот адрес открыт наравне с экспертом: профиль
 * есть у обоих, и в `MASTER_BLOCKED_ROUTES` его нет.
 *
 * Переезд закрывает последнюю дыру в нижней панели кабинета специалиста:
 * `/expert/profile` в ней закреплён, и пока он отвечал с FastAPI, панель
 * исчезала ровно там, куда только что нажали. У компании то же самое лечилось
 * только переездом `/profile`.
 *
 * Данных с сервера не приходит вовсе: форме нужна полная карточка со
 * специализациями, сегментами, городами, контактами и образованием, а гейт
 * получает краткую. Два источника правды об одной карточке — та же причина, по
 * которой так устроен и профиль компании.
 */

export const metadata: Metadata = {
  title: "Мой профиль — Кабинет специалиста",
  robots: { index: false, follow: false },
};

// Страница персональная: и меню, и содержимое зависят от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function ExpertProfilePage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/profile");

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/profile"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ExpertProfileClient />
    </ExpertShell>
  );
}
