import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { requireCompanyUser } from "@/lib/session";

import { ProfileClient } from "./ProfileClient";

/**
 * Профиль компании — порт templates/companies/profile.html и profile.js.
 *
 * Гейт здесь обязателен: nginx отдаёт /profile прямо этому сервису, и
 * middleware protect_dashboard_html на половине FastAPI запрос уже не видит.
 * Своей проверки страница не изобретает — та же requireCompanyUser, что у
 * /products и /orders.
 *
 * Данных с сервера не приходит вовсе: карточка компании нужна форме целиком,
 * с городами, точками продаж и телефонами, а `requireCompanyUser` получает
 * только её краткий вид. Отдать первый кадр отсюда значило бы держать два
 * источника правды об одной карточке — та же причина, по которой так устроен и
 * админский двойник этого экрана.
 *
 * Переезд закрывает дыру в нижней панели: /profile — один из четырёх
 * закреплённых в ней адресов, и пока он жил на FastAPI, панель на самой
 * странице профиля исчезала.
 */

export const metadata: Metadata = {
  title: "Профиль компании — Кабинет компании",
  robots: { index: false, follow: false },
};

export default async function CompanyProfilePage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/profile");

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/profile"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ProfileClient />
    </CabinetShell>
  );
}
