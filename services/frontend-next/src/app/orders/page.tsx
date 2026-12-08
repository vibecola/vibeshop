import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { requireCompanyUser } from "@/lib/session";

import { OrdersClient } from "./OrdersClient";

/**
 * Заказы компании — порт templates/companies/orders.html и static/js/orders.js.
 *
 * Гейт обязателен: nginx отдаёт /orders прямо этому сервису, и middleware
 * protect_dashboard_html на половине FastAPI запрос уже не видит. Своей
 * проверки страница не изобретает — та же `requireCompanyUser`, что у
 * /products и /analytics.
 *
 * Первого кадра с сервера здесь нет намеренно. Список тянется вместе со
 * статистикой и всё равно перечитывается фоном раз в две секунды: поставив этот
 * запрос перед TTFB, мы бы задержали отрисовку ради данных, которые устареют
 * раньше, чем человек дочитает шапку. Скелетон списка занимает то же место, что
 * и строки.
 *
 * Сайдбар кабинета на этой странице свёрнут в иконки (`compactSidebar`):
 * раскладка из двух панелей и без того делит ширину надвое, и 288 пикселей меню
 * рядом с ней оставляют от списка заказов колонку в одно слово. Так же вела
 * себя и страница на FastAPI — только там это делалось классом на `body` и
 * флагом в localStorage.
 */

export const metadata: Metadata = {
  title: "Заказы — Кабинет компании",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function OrdersPage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/orders");

  return (
    <CabinetShell
      user={user}
      company={company}
      emailStatus={emailStatus}
      offline={offline}
      current="/orders"
      compactSidebar
    >
      <OrdersClient />
    </CabinetShell>
  );
}
