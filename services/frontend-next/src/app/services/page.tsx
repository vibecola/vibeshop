import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { ServicesList } from "@/components/company-services/ServicesList";
import { requireCompanyUser } from "@/lib/session";

/**
 * Услуги компании — /services. Список с поиском, как /products; по нажатию —
 * страница услуги /services/{id}, новая — /services/new.
 *
 * Выезд дизайнера, замер, ремонт под ключ раньше попадали в /products
 * товарами за 1 ₽, потому что у товара цена обязательна для публикации. Здесь
 * у услуги формат цены («бесплатно», «от», «по запросу»), условия, сроки и
 * фото, а каталог остаётся каталогом.
 *
 * Гейт тот же, что у /profile: `requireCompanyUser`. Список экран читает сам:
 * услуг у компании не больше двадцати, и фильтруются они в браузере.
 */

export const metadata: Metadata = {
  title: "Услуги — Кабинет компании",
  robots: { index: false, follow: false },
};

export default async function CompanyServicesPage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/services");

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/services"
      emailStatus={emailStatus}
      offline={offline}
    >
      <ServicesList scope="me" />
    </CabinetShell>
  );
}
