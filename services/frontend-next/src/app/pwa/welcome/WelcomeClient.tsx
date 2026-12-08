"use client";

import { useEffect, useRef, useState } from "react";

import { Icon } from "@/components/icons";
import { PWA_WELCOME_DONE_PATH, type WelcomePage } from "@/lib/pwa-welcome";

import { Illustration } from "./illustrations";

/**
 * Экран вступления: одна страница на экране, «Назад» слева внизу, «Далее»
 * справа внизу, между ними точки. На последней странице правая кнопка
 * отправляет форму, а не листает: форма ставит куку «показано» и уводит в
 * кабинет (`done/route.ts`). «Пропустить» в шапке — та же форма.
 *
 * Форма настоящая, с `method="post"`, а не `fetch`: кука обязана прийти с
 * сервера (см. `lib/pwa-welcome.ts`), а навигация после ответа — обычный
 * редирект, которому не нужен ни `router`, ни `window.location`. Кнопки
 * ссылаются на неё через `form=`: сама форма лежит в конце разметки, чтобы
 * не оборачивать собой область прокрутки.
 *
 * Каркаса кабинета здесь нет по той же причине, что и у мастера настройки
 * профиля: панель разделов уместна там, куда человек уже попал, а не поверх
 * рассказа о ней. Раскладка при этом та же, что у `expert/setup`: `h-svh` с
 * прокруткой внутри `<main>`, верхняя безопасная зона снаружи области
 * прокрутки, полоса кнопок `sticky` с общей поправкой `--safe-bottom`.
 */

const FORM_ID = "pwa-welcome-done";

export function WelcomeClient({
  pages,
  next,
  finishLabel,
}: {
  pages: WelcomePage[];
  /** Куда уходить после «Начать»: скрытое поле формы. */
  next: string;
  /** Подпись правой кнопки на последней странице: «Начать» или «Войти». */
  finishLabel: string;
}) {
  const [index, setIndex] = useState(0);
  const [direction, setDirection] = useState<"forward" | "back">("forward");
  const mainRef = useRef<HTMLElement>(null);

  const last = index === pages.length - 1;
  const page = pages[index];

  function go(to: number) {
    if (to < 0 || to >= pages.length || to === index) return;
    setDirection(to > index ? "forward" : "back");
    setIndex(to);
  }

  /**
   * Появление страницы — тот же переход, что у карточки шага в мастере
   * настройки: сдвиг на 14px со стороны, откуда пришли, и прозрачность.
   * Переходом, а не keyframes: по вступлению возвращаются назад раньше, чем
   * доигрывает движение, и переход можно развернуть на полпути.
   */
  const [entered, setEntered] = useState(false);
  useEffect(() => {
    setEntered(false);
    const frame = requestAnimationFrame(() => setEntered(true));
    // Тексты разной длины: на коротком экране новая страница обязана начаться
    // сверху, а не с середины предыдущей.
    mainRef.current?.scrollTo({ top: 0 });
    return () => cancelAnimationFrame(frame);
  }, [index]);

  // Стрелки на клавиатуре: приложение ставят и на ноутбук.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "ArrowRight") go(index + 1);
      if (event.key === "ArrowLeft") go(index - 1);
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
    // `go` замыкает текущий индекс; подписка обновляется вместе с ним.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [index, pages.length]);

  return (
    /* `cabinet-root` — метка из globals.css: документ под этим экраном не
       прокручивается и не пружинит, иначе резинка на iOS уносит с собой
       полосу кнопок. */
    <div className="cabinet-root flex h-svh w-full flex-col overflow-hidden bg-background-light pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]">
      <header className="shrink-0 pt-[env(safe-area-inset-top)]">
        <div className="mx-auto flex h-14 w-full max-w-page-narrow items-center justify-between gap-3 px-4 md:px-6">
          <span className="flex items-center gap-2 text-[15px] font-bold tracking-tight text-neutral-text">
            {/* Обычный <img>: маленький локальный ресурс, тот же, что у ярлыка. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/pwa/icons/icon-192.png" alt="" className="size-7 rounded-lg" />
            Благоустрой
          </span>
          {/* На последней странице «Пропустить» не отличается от «Начать»,
              поэтому прячется. `invisible`, а не размонтирование: шапка не
              должна менять раскладку под пальцем. */}
          <button
            type="submit"
            form={FORM_ID}
            className={`-mr-2 flex h-10 items-center rounded-lg px-2 text-[14px] font-bold text-neutral-text-secondary transition-[color,scale] duration-fast ease-out active:scale-[0.97] md:hover:text-neutral-text ${
              last ? "invisible" : ""
            }`}
            tabIndex={last ? -1 : undefined}
          >
            Пропустить
          </button>
        </div>
      </header>

      <main ref={mainRef} className="flex flex-1 flex-col overflow-y-auto overscroll-contain">
        <div className="mx-auto flex w-full max-w-page-narrow grow flex-col px-4 py-4 md:px-6 md:py-8">
          <section
            // Ключ по странице: новый узел, и переход появления начинается с
            // чистого листа.
            key={page.key}
            aria-labelledby="pwa-welcome-title"
            className={`flex grow flex-col items-center justify-center transition-[opacity,transform] duration-base ease-settle ${
              entered
                ? "translate-x-0 opacity-100"
                : `opacity-0 ${
                    direction === "forward"
                      ? "motion-safe:translate-x-[14px]"
                      : "motion-safe:translate-x-[-14px]"
                  }`
            }`}
          >
            {/* Пропорция задана контейнером, а не картинкой: страницы сменяют
                друг друга без прыжка высоты. */}
            <div className="aspect-[4/3] w-full max-w-[400px] overflow-hidden rounded-3xl border border-gray-100 bg-white p-3 shadow-sm">
              <Illustration page={page.key} />
            </div>
            <h1
              id="pwa-welcome-title"
              className="mt-7 text-center text-[24px] font-bold leading-tight tracking-[-0.01em] text-neutral-text md:text-[28px]"
            >
              {page.title}
            </h1>
            <p className="mt-3 max-w-[440px] text-center text-[16px] leading-relaxed text-neutral-text-secondary md:text-[17px]">
              {page.text}
            </p>
          </section>
        </div>

        {/* Полоса прилипает к низу области прокрутки, а под короткой страницей
            просто стоит внизу экрана: колонка растянута `grow`. Нижнюю
            безопасную зону берём общей переменной, той же, что берут все, кто
            стоит на нижнем краю. */}
        <div className="sticky bottom-0 z-10 shrink-0 bg-background-light/90 pb-[calc(1rem+var(--safe-bottom))] pt-3 backdrop-blur-md">
          <div className="mx-auto flex w-full max-w-page-narrow items-center justify-between gap-3 px-4 md:px-6">
            {/* На первой странице «Назад» некуда, но место под ней остаётся:
                точки и «Далее» не должны переезжать при переходе. */}
            <button
              type="button"
              onClick={() => go(index - 1)}
              aria-label="Назад"
              tabIndex={index === 0 ? -1 : undefined}
              className={`flex size-12 shrink-0 items-center justify-center rounded-xl border border-gray-200 bg-white text-neutral-text-secondary transition-[scale,background-color] duration-fast ease-out active:scale-[0.97] md:hover:bg-gray-50 ${
                index === 0 ? "invisible" : ""
              }`}
            >
              <Icon name="arrow_back" className="text-xl" />
            </button>

            <div className="flex items-center gap-1.5" aria-hidden="true">
              {pages.map((item, dot) => (
                <span
                  key={item.key}
                  className={`h-2 rounded-full transition-[width,background-color] duration-base ease-settle ${
                    dot === index ? "w-6 bg-primary" : "w-2 bg-gray-300"
                  }`}
                />
              ))}
            </div>
            <span className="sr-only" aria-live="polite">
              Страница {index + 1} из {pages.length}
            </span>

            {/* Ключи обязательны. Без них React переиспользует один узел
                <button>, только меняя `type` с button на submit, и нажатие,
                которое привело на последнюю страницу, заканчивается отправкой
                формы: обработчик отработал, React синхронно перерисовал, а
                действие по умолчанию браузер выполняет уже у кнопки-submit. */}
            {last ? (
              <button
                key="finish"
                type="submit"
                form={FORM_ID}
                className="flex h-12 min-w-[132px] items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-primary-dark"
              >
                {finishLabel}
                <Icon name="check" className="shrink-0 text-xl" />
              </button>
            ) : (
              <button
                key="next"
                type="button"
                onClick={() => go(index + 1)}
                className="flex h-12 min-w-[132px] items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-primary-dark"
              >
                Далее
                <Icon name="arrow_forward" className="shrink-0 text-xl" />
              </button>
            )}
          </div>
        </div>
      </main>

      <form id={FORM_ID} method="post" action={PWA_WELCOME_DONE_PATH} hidden>
        <input type="hidden" name="next" value={next} />
      </form>
    </div>
  );
}
