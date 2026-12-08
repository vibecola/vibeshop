import type { Metadata } from "next";

import { CabinetShell } from "@/components/cabinet/CabinetShell";
import { VideosClient } from "@/components/videos/VideosClient";
import { requireCompanyUser } from "@/lib/session";
import { COMPANY_VIDEOS_SCOPE } from "@/lib/videos-scope";

/**
 * Ролики компании — порт companies/videos.html и static/js/cabinet-videos.js.
 *
 * Экран общий с кабинетом специалиста: в оригинале оба кабинета обслуживал один
 * `cabinet-videos.js` и один include разметки, а шаблоны различались четырьмя
 * строками текста. Здесь эти строки приезжают областью `COMPANY_VIDEOS_SCOPE` —
 * см. `src/lib/videos-scope.ts`.
 *
 * Гейт обязателен: nginx отдаёт /videos прямо этому сервису, и middleware
 * `protect_dashboard_html` на половине FastAPI запрос уже не видит. Своей
 * проверки страница не изобретает — та же `requireCompanyUser`, что у товаров и
 * заказов.
 *
 * Данных с сервера здесь не приходит вовсе. Список идёт в Typesense по
 * временному ключу автора и всё равно перезапрашивается на каждую вкладку и
 * каждый символ в поиске, так что ставить первый такой поход перед TTFB не за
 * что. Сервер решает только «кто пришёл».
 */

export const metadata: Metadata = {
  title: "Видео — Кабинет компании",
  robots: { index: false, follow: false },
};

export default async function VideosPage() {
  const { user, company, emailStatus, offline } = await requireCompanyUser("/videos");

  return (
    <CabinetShell
      user={user}
      company={company}
      current="/videos"
      emailStatus={emailStatus}
      offline={offline}
    >
      <VideosClient scope={COMPANY_VIDEOS_SCOPE} />
    </CabinetShell>
  );
}
