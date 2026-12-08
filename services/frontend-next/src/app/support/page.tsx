import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { requireCompanyUser } from "@/lib/session";

import { SupportClient } from "./SupportClient";

/**
 * Техподдержка компании — порт templates/companies/support.html и
 * static/js/support.js.
 *
 * Гейт обязателен: nginx отдаёт /support прямо этому сервису, и middleware
 * protect_dashboard_html на половине FastAPI запрос уже не видит.
 *
 * Первого кадра с сервера нет намеренно. Список обращений всё равно живёт на
 * событиях сокета и обновляется через долю секунды после гидрации; поставив
 * этот запрос перед TTFB, мы задержали бы отрисовку ради данных, которые
 * устареют раньше, чем человек дочитает заголовок.
 *
 * Сайдбар свёрнут в иконки, как у заказов: экран и без того поделён на список и
 * переписку, и 288 пикселей меню рядом оставляют от списка колонку в слово.
 */

export const metadata: Metadata = {
  title: "Техподдержка — Кабинет компании",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function SupportPage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/support");

  return (
    <CabinetShell
      user={user}
      company={company}
      emailStatus={emailStatus}
      offline={offline}
      current="/support"
      compactSidebar
    >
      <SupportClient />
    </CabinetShell>
  );
}
