import type { Metadata } from "next";

import { CabinetProviders } from "@/components/cabinet/CabinetProviders";
import { FontIcons } from "@/components/icons/FontIcons";
import { TrackerScripts } from "@/components/site/TrackerScripts";
import { requireSpecialistUser } from "@/lib/session";

import { SetupClient } from "./SetupClient";

/**
 * Мастер настройки профиля специалиста — порт `templates/experts/setup.html`
 * и `static/js/expert-setup.js` (NEC-523).
 *
 * ### Гейт: та же `requireSpecialistUser`, и новой функции не понадобилось
 *
 * Выглядит как ловушка: гейт сам уводит на `/expert/setup` тех, у кого профиль
 * не заполнен, значит на самом мастере он должен зациклиться. Не зацикливается:
 * обе проверки внутри спрашивают путь, и написаны они были ровно под эту
 * страницу — тем же приёмом, каким `requireCompanyUser` знает про
 * `/company/setup`:
 *
 * - `needsSetup && path !== "/expert/setup"` — «гнать в мастер всех, кроме тех,
 *   кто уже в мастере»;
 * - `!needsSetup && path === "/expert/setup"` — «а заполненного из мастера
 *   увести»: второй раз проходить его нечего, и так же поступал auth-guard.js.
 *
 * То есть эта страница требует залогиненного специалиста, но не требует
 * заполненного профиля, и отдельная функция в `session.ts` завела бы второе
 * правило про то же самое. Мастеру (роли `master`) адрес открыт наравне с
 * экспертом: профиль есть у обоих, и в `MASTER_BLOCKED_ROUTES` его нет.
 *
 * Следствие, унаследованное от оригинала: перезагрузка страницы посреди
 * мастера уводит в кабинет — имя уже сохранено, значит `needsSetup` больше не
 * выполняется. Это не потеря: остальные поля живут в `/expert/profile`, и
 * последний шаг об этом прямо говорит.
 *
 * ### Оболочки кабинета здесь нет
 *
 * Причина разобрана в `SetupClient`: до заполненного имени `requireSpecialistUser`
 * возвращает с любого адреса кабинета обратно сюда, поэтому меню из пяти
 * кнопок было бы навигацией, которая никуда не ведёт. В оригинале оно и было
 * выключено (`lockSidebarForSetup`). Провайдеры при этом нужны те же самые:
 * тосты, подтверждения и контекст событий трекера, — их и включаем поимённо
 * тем же `CabinetProviders`, что стоит внутри оболочек.
 *
 * `FontIcons` обязателен: секции формы (`ContactsSection`, `sections.tsx`) ещё
 * рисуют значки лигатурами шрифта, и без preload с выводом из перевода на
 * экране остаются их имена словами.
 */

export const metadata: Metadata = {
  title: "Настройка профиля — Кабинет специалиста",
  robots: { index: false, follow: false },
};

// Страница персональная и вся зависит от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function ExpertSetupPage() {
  const { user, specialist, offline } = await requireSpecialistUser("/expert/setup");

  return (
    <>
      <FontIcons />
      <TrackerScripts recorder />
      <CabinetProviders user={user} specialist={specialist} offline={offline}>
        <SetupClient />
      </CabinetProviders>
    </>
  );
}
