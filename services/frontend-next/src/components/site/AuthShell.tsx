import { assetQuery } from "@/lib/env";

/**
 * Рамка страниц авторизации: вход, запрос ссылки восстановления и смена
 * пароля по ссылке.
 *
 * В Jinja эта разметка была написана трижды — login.html,
 * forgot-password.html, recover-password.html, — и все три раза посимвольно
 * одинаково: два размытых пятна фона, логотип со ссылкой на главную, колонка
 * `max-w-md`. Копия номер четыре появилась бы на `/payment/return`, поэтому
 * место у неё здесь одно.
 *
 * Серверный компонент: `assetQuery()` читает `ASSET_VERSION`, которого в
 * браузере нет вовсе. Все три страницы всё равно серверные, а состояние живёт
 * в клиентских детях.
 *
 * Геометрия взята от входа (`justify-center`), а не от двух страниц
 * восстановления (`pt-16 pb-10`): у одной рамки не может быть двух вертикалей,
 * а карточка входа выше обеих и выбор виден на ней сильнее.
 *
 * **Высота меряется в `svh`, а не `vh`.** `100vh` на телефоне — это высота
 * окна с убранной панелью браузера, то есть больше видимой части: страница
 * получает прокрутку на пустом месте, а низ карточки уезжает под адресную
 * строку. `svh` — всегда видимая часть, независимо от того, свёрнута панель
 * или нет. Это то же правило, по которому корень кабинета меряется `h-svh`
 * (см. `notes/cabinet-shell.md`), только здесь достаточно `min-`: карточка
 * регистрации выше экрана честно, и прокрутка ей нужна.
 *
 * Безопасные зоны прибавлены к отступам, а не заданы вместо них: в
 * установленном приложении сверху часы и вырез, снизу индикатор «домой», и без
 * поправки логотип уезжает под первое, а ссылка под форму — под второй.
 * В браузере обе `env()` равны нулю, и остаются обычные 1.5rem.
 *
 * Третье слагаемое снизу — `--cookie-banner-h` от `CookieConsent`. Плашка
 * `fixed` и закрывает нижние ~100px экрана, то есть ровно кнопку отправки; на
 * коротком телефоне страница помещается целиком, прокручивать нечего, и кнопка
 * становится недостижимой. Пока плашка на экране, карточка стоит выше неё;
 * приняли cookie — переменной нет, и `var(…, 0px)` возвращает всё на место.
 */
export function AuthShell({ children }: { children: React.ReactNode }) {
  const v = assetQuery();

  return (
    <div className="relative flex min-h-svh w-full flex-col items-center justify-center overflow-hidden px-4 pt-[calc(1.5rem+env(safe-area-inset-top))] pb-[calc(1.5rem+env(safe-area-inset-bottom)+var(--cookie-banner-h,0px))]">
      {/* Декоративный фон */}
      <div className="pointer-events-none absolute inset-0 z-0 opacity-40">
        <div className="absolute -top-[20%] -left-[10%] h-[70%] w-[70%] rounded-full bg-gradient-to-br from-primary/20 to-transparent blur-3xl" />
        <div className="absolute top-[40%] -right-[10%] h-[60%] w-[60%] rounded-full bg-gradient-to-tl from-primary/10 to-transparent blur-3xl" />
      </div>

      <div className="layout-container z-10 flex w-full max-w-md flex-col">
        {/* Логотип на телефоне ниже: это единственный блок над карточкой,
            который можно ужать, а выигранные 28px решают, помещается форма
            целиком или начинает прокручиваться. */}
        <div className="mb-6 flex justify-center sm:mb-8">
          <a href="/" title="На главную" className="block transition-transform hover:scale-[1.02]">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={`/static/blago.png${v}`}
              alt="Благоустрой"
              className="block h-auto max-h-[72px] w-auto rounded-xl sm:max-h-[100px]"
            />
          </a>
        </div>

        {children}
      </div>
    </div>
  );
}
