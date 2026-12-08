import type { Metadata } from "next";

import { CabinetProviders } from "@/components/cabinet/CabinetProviders";
import { FontIcons } from "@/components/icons/FontIcons";
import { TrackerScripts } from "@/components/site/TrackerScripts";
import { requireCompanyUser } from "@/lib/session";

import { SetupClient } from "./SetupClient";

/**
 * Мастер настройки профиля компании — порт `templates/companies/setup.html` и
 * `static/js/company-setup.js` (NEC-523).
 *
 * ### Гейт: та же `requireCompanyUser`, и новой функции не понадобилось
 *
 * Выглядит как ловушка: гейт сам уводит на `/company/setup` тех, у кого профиль
 * не заполнен, значит на самом мастере он должен зациклиться. Не зацикливается:
 * проверка внутри спрашивает путь, и написана она была ровно под эту страницу —
 * `!company?.name && path !== "/company/setup"`, то есть «гнать в мастер всех,
 * кроме тех, кто уже в мастере».
 *
 * Обратной проверки («заполненного из мастера увести»), в отличие от мастера
 * специалиста, здесь нет, и это не пропуск. Мастер компании законно открывают
 * второй раз: он умеет дозаполнять карточку, и оригинал ровно это и делал —
 * подставлял название, логотип и описание, а кнопку первого шага переименовывал
 * в «Сохранить и продолжить». Увести отсюда человека с заполненным названием
 * значило бы закрыть единственный экран, где всё это спрашивают по порядку.
 *
 * Админ сюда попадает, но мастер ему бесполезен: своей компании у него нет, и
 * `/api/companies/me` ответит 404, а `POST /api/companies` — 403. Отдельного
 * запрета не заводим: гейт для этого пришлось бы учить второму правилу про то
 * же самое, а `requireCompanyUser` уже пускает админа во все экраны кабинета.
 *
 * ### Оболочки кабинета здесь нет
 *
 * Причина разобрана в `SetupClient`: до заполненного названия
 * `requireCompanyUser` возвращает с любого адреса кабинета обратно сюда,
 * поэтому меню из пяти кнопок было бы навигацией, которая никуда не ведёт. В
 * оригинале оно и было выключено (`unlockNav` включал его только после создания
 * компании). Провайдеры при этом нужны те же самые: тосты, подтверждения и
 * контекст событий трекера, — их и включаем поимённо тем же
 * `CabinetProviders`, что стоит внутри оболочек.
 *
 * `FontIcons` обязателен: части формы (`CityPicker`, секции) ещё рисуют значки
 * лигатурами шрифта, и без preload с выводом из перевода на экране остаются их
 * имена словами.
 */

export const metadata: Metadata = {
  title: "Настройка профиля — Кабинет компании",
  robots: { index: false, follow: false },
};

// Страница персональная и вся зависит от того, кто пришёл.
export const dynamic = "force-dynamic";

export default async function CompanySetupPage() {
  const { user, company, offline } = await requireCompanyUser("/company/setup");

  return (
    <>
      <FontIcons />
      <TrackerScripts recorder />
      <CabinetProviders user={user} company={company} offline={offline}>
        <SetupClient />
      </CabinetProviders>
    </>
  );
}
