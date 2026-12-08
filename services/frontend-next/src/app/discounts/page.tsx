import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { requireCompanyUser } from "@/lib/session";

import { DiscountsClient } from "./DiscountsClient";

/**
 * Экран «Промокод» — /discounts (NEC-612).
 *
 * Компания ставит одну скидку на свой каталог: процент, весь каталог или
 * отмеченные категории и товары, и по какой день. Действует она сразу. Цены в
 * товарах она не меняет: покупатель видит её только в корзине приложения,
 * промокодом «БЛАГО», а карточки товаров показывают полную цену.
 *
 * Адрес прежний, `/discounts`: на него уже ведут закладки и ссылки.
 *
 * Гейт тот же, что у остальных экранов кабинета: `requireCompanyUser`. Саму
 * скидку экран читает из браузера: она одна, и серверной выдачи ради неё
 * заводить незачем.
 */

export const metadata: Metadata = {
  title: "Промокод — Кабинет компании",
  robots: { index: false, follow: false },
};

export default async function CompanyDiscountsPage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/discounts");

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/discounts"
      emailStatus={emailStatus}
      offline={offline}
    >
      <DiscountsClient />
    </CabinetShell>
  );
}
