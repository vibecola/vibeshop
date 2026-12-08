"use client";

import { useEffect, useRef, useState } from "react";

import { Icon, type IconName } from "@/components/icons";
import { logoutAndLeave } from "@/lib/auth-client";
import { DONE_STEP, TOTAL_STEPS } from "@/lib/company-setup";

import { STEP_ICONS, StepBody } from "./steps";
import { useCompanySetup } from "./useCompanySetup";

/**
 * Мастер настройки профиля компании — экран.
 *
 * Каркаса кабинета здесь нет намеренно, и это не упрощение, а порт поведения.
 * Оригинал расширял `companies/dashboard.html`, но меню в нём было выключено
 * (`unlockNav` возвращал его только после создания компании): до заполненного
 * названия в кабинете нечего показывать, а `requireCompanyUser` уводит с любого
 * его адреса обратно сюда. То есть панель из пяти кнопок, ни одна из которых
 * никуда не ведёт, — не навигация, а ловушка: человек жмёт и возвращается на то
 * же место. Выключенное меню решало это тем же способом, только оставляя на
 * экране пять серых пятен.
 *
 * Поэтому здесь одна колонка и один выход наружу — «Выйти» в шапке. Он же был
 * единственным живым пунктом и в оригинале.
 *
 * Разблокировка меню на первом шаге не переносилась вместе с ним: разблокировать
 * нечего, а имя компании в сайдбаре рисует сервер при следующем заходе в
 * кабинет. По той же причине выход с шестого шага идёт документом, а не
 * роутером, — см. `Done` ниже.
 *
 * Высота — `--app-h` (`svh`, в установленном приложении плюс верхняя зона, см.
 * globals.css) с прокруткой внутри `<main>`, как у кабинета: верхняя
 * безопасная зона стоит СНАРУЖИ области прокрутки, иначе на прокрутке
 * содержимое проезжает под часы установленного приложения. Полоса действий
 * внизу — `sticky`, а не `fixed`: `fixed bottom-0` отмеряется от края окна, а
 * не от области прокрутки.
 */

export function SetupClient() {
  const setup = useCompanySetup();
  const { state, step, meta, direction, busy, company } = setup;

  const mainRef = useRef<HTMLElement>(null);
  const done = step === DONE_STEP;

  /**
   * Появление карточки шага.
   *
   * Переходом, а не keyframes: переход можно перехватить и развернуть на
   * полпути, а мастер проходят быстро и иногда возвращаются назад раньше, чем
   * доиграла анимация. Уезжающий шаг при этом не анимируется вовсе: 180 мс, за
   * которые на экране нет ничего, читаются как задержка, а не как переход.
   */
  const [entered, setEntered] = useState(false);
  useEffect(() => {
    setEntered(false);
    const frame = requestAnimationFrame(() => setEntered(true));
    // Шаги разной высоты: без возврата наверх человек попадает на середину
    // следующего вопроса. Прокручивается `<main>`, окно здесь не двигается.
    mainRef.current?.scrollTo({ top: 0 });
    return () => cancelAnimationFrame(frame);
  }, [step]);

  const primaryLabel = busy
    ? "Сохраняем…"
    : step === TOTAL_STEPS
      ? "Завершить настройку"
      : step === 1
        ? "Продолжить"
        : "Далее";

  // «Пропустить» есть у необязательных шагов. На последнем он тоже нужен: там
  // главная кнопка сохраняет график, а пропустить его — законное решение, и
  // именно так работала кнопка «Заполню позже» в оригинале.
  const showSkip = !done && meta.optional;

  return (
    /* `cabinet-root` — метка из globals.css: документ под этим экраном не
       прокручивается и не пружинит. Прокрутка резинкой на iOS уносит с собой
       весь fixed-слой, а полоса действий обязана стоять на месте. */
    <div className="cabinet-root flex h-[var(--app-h)] w-full flex-col overflow-hidden bg-[#f7f8fa] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]">
      <header className="shrink-0 border-b border-gray-100 bg-white pt-[env(safe-area-inset-top)]">
        <div className="mx-auto w-full max-w-page-narrow px-4 md:px-6">
          <div className="flex h-14 items-center justify-between gap-3">
            <span className="text-[15px] font-bold tracking-tight text-neutral-text">
              Настройка профиля
            </span>
            <button
              type="button"
              onClick={() => void logoutAndLeave()}
              className="-mr-2 flex h-10 items-center gap-1.5 rounded-lg px-2 text-[13px] font-bold text-neutral-text-secondary transition-colors md:hover:text-red-500"
            >
              <Icon name="logout" className="text-lg" />
              Выйти
            </button>
          </div>

          {/* Полоса прогресса уходит с экрана «готово»: там уже всё пройдено, и
              заполненная до конца полоса — это лишняя строка над поздравлением.
              Так же прятал её оригинал. */}
          {!done ? (
            <>
              <div className="flex items-baseline justify-between gap-3 pb-1.5">
                <span className="text-[11px] font-bold uppercase tracking-widest text-neutral-text-secondary">
                  Шаг {step} из {TOTAL_STEPS}
                </span>
                <span className="truncate text-[13px] font-bold text-neutral-text">{meta.name}</span>
              </div>
              <div
                className="flex gap-1.5 pb-3"
                role="progressbar"
                aria-valuemin={1}
                aria-valuemax={TOTAL_STEPS}
                aria-valuenow={step}
                aria-label={`Шаг ${step} из ${TOTAL_STEPS}: ${meta.name}`}
              >
                {Array.from({ length: TOTAL_STEPS }, (_, index) => index + 1).map((index) => (
                  <span
                    key={index}
                    className={`h-1.5 flex-1 rounded-full transition-colors duration-slow ease-out ${
                      index < step ? "bg-primary" : index === step ? "bg-primary/50" : "bg-gray-200"
                    }`}
                  />
                ))}
              </div>
            </>
          ) : (
            <div className="pb-3" />
          )}
        </div>
      </header>

      <main ref={mainRef} className="flex flex-1 flex-col overflow-y-auto overscroll-contain">
        {/* `grow`, а не `flex-1`: базис в ноль отдал бы высоту колонки на откуп
            минимальному размеру содержимого, а здесь она должна быть
            естественной и растягиваться до низа только на коротком шаге —
            тогда полоса действий стоит внизу экрана, а не под карточкой. */}
        <div className="mx-auto w-full max-w-page-narrow grow px-4 py-5 md:px-6 md:py-8">
          {state === "loading" ? <Skeleton /> : null}

          {state === "error" ? (
            <ErrorCard onRetry={setup.reload} />
          ) : state === "ready" ? (
            <>
              {step === 1 && !company ? (
                <p className="mb-4 text-[15px] leading-normal text-neutral-text-secondary">
                  Ваша компания будет в каталоге Благоустрой. Пять коротких шагов, около двух минут.
                </p>
              ) : null}

              <section
                // Ключ по шагу: новая карточка это новый узел, и переход
                // появления начинается с чистого листа.
                key={step}
                // При `prefers-reduced-motion` сдвига нет вовсе: класс сдвига
                // стоит под `motion-safe`, а не гасится вторым правилом поверх
                // первого. Прозрачность остаётся: это не движение, и она
                // помогает понять, что шаг сменился.
                className={`rounded-2xl border border-gray-100 bg-white p-4 shadow-sm transition-[opacity,transform] duration-base ease-settle md:p-8 ${
                  entered
                    ? "translate-x-0 opacity-100"
                    : `opacity-0 ${
                        direction === "forward"
                          ? "motion-safe:translate-x-[14px]"
                          : "motion-safe:translate-x-[-14px]"
                      }`
                }`}
              >
                {done ? (
                  <Done logo={setup.shownLogo} name={setup.form.name} />
                ) : (
                  <>
                    <div className="mb-5 flex items-start gap-3">
                      <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                        <Icon name={STEP_ICONS[step]} className="text-[24px]" />
                      </span>
                      <div className="min-w-0">
                        <h1 className="text-[21px] font-bold leading-tight tracking-[-0.01em] text-neutral-text md:text-2xl">
                          {meta.title}
                        </h1>
                        <p className="mt-1 text-[13px] leading-snug text-neutral-text-secondary md:text-sm">
                          {meta.sub}
                        </p>
                      </div>
                    </div>

                    <StepBody setup={setup} />
                  </>
                )}
              </section>
            </>
          ) : null}
        </div>

        {/* Полоса прилипает к низу области прокрутки, а под коротким шагом
            просто стоит внизу экрана: колонка растянута `grow`. Своего отступа
            под нижнюю панель здесь не нужно — панели на этом экране нет, а
            нижнюю безопасную зону берём общей переменной, той же, что берут все,
            кто стоит на нижнем крае. */}
        {state === "ready" && !done ? (
          <div className="sticky bottom-0 z-10 shrink-0 border-t border-gray-100 bg-white/90 pb-[calc(0.75rem+var(--safe-bottom))] pt-3 backdrop-blur-md">
            <div className="mx-auto flex w-full max-w-page-narrow items-center gap-2 px-4 md:px-6">
              {step > 1 ? (
                <button
                  type="button"
                  onClick={setup.back}
                  disabled={busy}
                  aria-label="Назад"
                  className="flex size-12 shrink-0 items-center justify-center rounded-xl border border-gray-200 text-neutral-text-secondary transition-[scale,background-color] duration-fast ease-out active:scale-[0.97] disabled:opacity-50 md:hover:bg-gray-50"
                >
                  <Icon name="arrow_back" className="text-xl" />
                </button>
              ) : null}

              {showSkip ? (
                <button
                  type="button"
                  onClick={setup.skip}
                  disabled={busy}
                  className="flex h-12 shrink-0 items-center rounded-xl px-3 text-[15px] font-bold text-neutral-text-secondary transition-[scale,color] duration-fast ease-out active:scale-[0.97] disabled:opacity-50 md:hover:text-neutral-text"
                >
                  Позже
                </button>
              ) : null}

              <button
                type="button"
                onClick={() => void setup.forward()}
                disabled={busy}
                className="flex h-12 min-w-0 flex-1 items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] disabled:opacity-60 md:hover:bg-primary-dark"
              >
                <span className="truncate">{primaryLabel}</span>
                {/* Значок не исчезает на время сохранения, а сменяется
                    вертушкой: пропав, он менял бы ширину надписи под самым
                    пальцем ровно в тот момент, когда её читают. */}
                <Icon
                  name={busy ? "progress_activity" : step === TOTAL_STEPS ? "check" : "arrow_forward"}
                  className={`shrink-0 text-xl ${busy ? "animate-spin" : ""}`}
                />
              </button>
            </div>

            {/* Строка стоит всё время, пока шаг необязательный, а не только
                пока он пуст: появляясь и исчезая на первом введённом символе,
                она двигала бы полосу кнопок под пальцем. */}
            {showSkip ? (
              <p className="mx-auto mt-2 w-full max-w-page-narrow px-4 text-center text-[12px] leading-snug text-neutral-text-secondary md:px-6">
                Этот шаг необязательный. Всё можно заполнить позже, в профиле.
              </p>
            ) : null}
          </div>
        ) : null}
      </main>
    </div>
  );
}

// ─── Шаг 6: готово ──────────────────────────────────────────────

/** Что делать дальше: три подсказки и два выхода в кабинет. */
const NEXT_STEPS: { icon: IconName; tone: string; title: string; sub: string }[] = [
  {
    icon: "inventory_2",
    tone: "bg-primary/10 text-primary",
    title: "Добавьте товары",
    sub: "Начните с популярных позиций.",
  },
  {
    icon: "upload_file",
    tone: "bg-emerald-500/10 text-emerald-500",
    title: "Загрузите каталог",
    sub: "Импорт из файла или по ссылке.",
  },
  {
    icon: "link",
    tone: "bg-amber-500/10 text-amber-500",
    title: "Поделитесь ссылкой",
    sub: "Отправьте её своим клиентам.",
  },
];

/**
 * Выход из мастера идёт документом, а не роутером.
 *
 * Кабинет рисует сервер по свежей карточке: название и логотип стоят в сайдбаре
 * и в нижней панели, а гейт `requireCompanyUser` только что перестал уводить
 * сюда. Клиентский переход показал бы кабинет таким, каким он был до мастера, —
 * с пустым именем и с редиректом обратно.
 */
function leave(path: string) {
  window.location.assign(path);
}

function Done({ logo, name }: { logo: string | null; name: string }) {
  return (
    <div className="text-center">
      <div className="relative mb-5 inline-flex items-center justify-center">
        <span className="absolute inset-0 rounded-full bg-emerald-400/30 blur-xl" />
        <span className="relative flex size-20 items-center justify-center rounded-full bg-emerald-500 shadow-lg shadow-emerald-500/30">
          <Icon name="check" className="text-[42px] text-white" />
        </span>
      </div>

      <h1 className="text-[22px] font-bold leading-tight tracking-[-0.01em] text-neutral-text md:text-[28px]">
        Профиль готов
      </h1>
      <p className="mx-auto mt-2 max-w-md text-sm leading-normal text-neutral-text-secondary md:text-base">
        Добавьте первый товар, и клиенты начнут вас находить.
      </p>

      {/* Карточка компании такой, какой её увидят: имя и логотип вместе. Это
          единственное место в мастере, где видно результат целиком, — до этого
          логотип и название спрашивали на разных шагах. */}
      <div className="mx-auto mt-6 flex max-w-sm items-center gap-3 rounded-xl border border-gray-100 bg-[#f8fafc] p-3 text-left">
        <span className="flex size-12 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-gray-200 bg-white">
          {logo ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={logo} alt="" className="size-full object-contain p-1" />
          ) : (
            <Icon name="storefront" className="text-[22px] text-gray-300" />
          )}
        </span>
        <span className="min-w-0">
          <span className="block truncate text-sm font-bold text-neutral-text">
            {name.trim() || "Ваша компания"}
          </span>
          <span className="mt-0.5 block text-xs text-neutral-text-secondary">
            Так вас увидят покупатели.
          </span>
        </span>
      </div>

      <div className="mt-6 grid grid-cols-1 gap-3 text-left sm:grid-cols-3">
        {NEXT_STEPS.map((item) => (
          <div key={item.title} className="rounded-xl border border-gray-100 bg-[#f8fafc] p-3">
            <span
              className={`mb-2 flex size-9 items-center justify-center rounded-lg ${item.tone}`}
            >
              <Icon name={item.icon} className="text-xl" />
            </span>
            <p className="text-xs font-bold text-neutral-text">{item.title}</p>
            <p className="mt-0.5 text-[11px] leading-snug text-neutral-text-secondary">{item.sub}</p>
          </div>
        ))}
      </div>

      <div className="mt-7 flex flex-col gap-3 sm:flex-row">
        <button
          type="button"
          onClick={() => leave("/profile")}
          className="flex h-12 flex-1 items-center justify-center gap-2 rounded-xl border border-gray-200 text-[15px] font-bold text-neutral-text-secondary transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-gray-50 md:hover:text-neutral-text"
        >
          <Icon name="tune" className="text-lg" />
          Дополнить профиль
        </button>
        <button
          type="button"
          onClick={() => leave("/add-product")}
          className="flex h-12 flex-1 items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-primary-dark"
        >
          <span className="truncate">Добавить первый товар</span>
          <Icon name="arrow_forward" className="shrink-0 text-xl" />
        </button>
      </div>
    </div>
  );
}

function Skeleton() {
  return (
    <div className="animate-pulse rounded-2xl border border-gray-100 bg-white p-4 shadow-sm md:p-8">
      <div className="mb-5 flex items-start gap-3">
        <div className="size-11 shrink-0 rounded-xl bg-gray-200" />
        <div className="flex-1 space-y-2 pt-1">
          <div className="h-5 w-1/2 rounded bg-gray-200" />
          <div className="h-3 w-3/4 rounded bg-gray-100" />
        </div>
      </div>
      <div className="h-[52px] w-full rounded-lg bg-gray-100" />
    </div>
  );
}

function ErrorCard({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="flex flex-col items-center gap-4 rounded-2xl border border-gray-100 bg-white p-8 text-center shadow-sm">
      <Icon name="cloud_off" className="text-[44px] text-gray-300" />
      <div>
        <p className="text-[17px] font-bold text-neutral-text">Не удалось загрузить</p>
        <p className="mt-1 text-sm text-neutral-text-secondary">
          Проверьте связь и попробуйте ещё раз.
        </p>
      </div>
      <button
        type="button"
        onClick={onRetry}
        className="flex h-11 items-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-primary-dark"
      >
        <Icon name="refresh" className="text-xl" />
        Повторить
      </button>
    </div>
  );
}
