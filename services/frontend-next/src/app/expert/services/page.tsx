import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { requireSpecialistUser } from "@/lib/session";

import { ServicesClient } from "./ServicesClient";

/**
 * «Услуги и цены» — прайс мастера: работы из словаря или своими словами, с
 * ценой-ориентиром.
 *
 * Только у мастера: эксперта `requireSpecialistUser` уводит на портфолио
 * (`MASTER_ONLY_ROUTES`), сервер ответил бы ему 403. Отдельный экран, а не
 * секция профиля: работ у мастера два-три десятка, и в профиле они превратили
 * бы шесть секций в ленту без конца — та же причина, по которой услуги
 * компании разнесены на список и страницу.
 *
 * Данные грузит браузер, как у профиля: гейт получает краткую карточку, а
 * форме нужен прайс целиком.
 */

export const metadata: Metadata = {
  title: "Услуги и цены — Кабинет мастера",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertServicesPage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/services");

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/services"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ServicesClient />
    </ExpertShell>
  );
}
