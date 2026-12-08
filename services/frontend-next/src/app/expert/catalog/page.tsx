import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { CatalogClient } from "@/components/expert-catalog/CatalogClient";
import { requireSpecialistUser } from "@/lib/session";

/**
 * Каталог товаров специалиста — порт templates/experts/catalog.html и
 * static/js/catalog.js.
 *
 * Гейт обязателен: nginx отдаёт /expert/catalog прямо этому сервису, и
 * middleware protect_dashboard_html на половине FastAPI запрос уже не видит.
 * Своих правил страница не выводит — та же `requireSpecialistUser`, что у
 * остальных экранов кабинета специалиста. Раздел открыт и мастеру: чужой
 * каталог смотрят все, а `MASTER_BLOCKED_ROUTES` закрывает только то, чего у
 * мастера нет вовсе.
 *
 * Сервер рисует каркас: выдача идёт в Typesense из браузера по публичному
 * ключу и перезапрашивается на каждую букву в поиске, значит ставить её перед
 * TTFB нечего. Пока она едет, на месте сетки стоит скелетон — как в оригинале.
 */

export const metadata: Metadata = {
  title: "Каталог товаров — Кабинет специалиста",
  robots: { index: false, follow: false },
};

// Страница персональная: меню и баннеры зависят от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function ExpertCatalogPage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/catalog");

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/catalog"
      emailStatus={emailStatus}
      offline={offline}
    >
      <CatalogClient />
    </ExpertShell>
  );
}
