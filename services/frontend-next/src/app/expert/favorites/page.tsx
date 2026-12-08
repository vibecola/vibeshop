import type { Metadata } from "next";

import { ExpertShell } from "@/components/cabinet/ExpertShell";
import { FavoritesClient } from "@/components/expert-catalog/FavoritesClient";
import { requireSpecialistUser } from "@/lib/session";

/**
 * Избранное специалиста — порт templates/experts/favorites.html и
 * static/js/favorites.js.
 *
 * Гейт тот же, что у каталога: nginx отдаёт адрес сюда, и middleware на
 * половине FastAPI запрос уже не видит.
 *
 * Список грузится из браузера: ручка `/api/favorites/` личная, а страница и так
 * закрыта авторизацией — краулеру её не видно (`Disallow` на /expert/,
 * `X-Robots-Tag` и метаданные ниже), поэтому ставить поход за ней перед TTFB
 * незачем.
 */

export const metadata: Metadata = {
  title: "Избранное — Кабинет специалиста",
  robots: { index: false, follow: false },
};

export const dynamic = "force-dynamic";

export default async function ExpertFavoritesPage() {
  const { user, specialist, emailStatus, offline } =
    await requireSpecialistUser("/expert/favorites");

  return (
    <ExpertShell
      user={user}
      specialist={specialist}
      current="/expert/favorites"
      emailStatus={emailStatus}
      offline={offline}
    >
      <FavoritesClient />
    </ExpertShell>
  );
}
