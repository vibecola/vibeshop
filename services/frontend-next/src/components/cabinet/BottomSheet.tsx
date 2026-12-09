"use client";

import { useEffect, useRef } from "react";

import { Icon } from "@/components/icons";

import { useDialogFocus } from "./useDialogFocus";
import { useKeyboardInset } from "./useKeyboardInset";
import { useSheetDrag } from "./useSheetDrag";

/**
 * Поверхность, которая на телефоне выезжает снизу, а на широком экране стоит
 * посреди экрана обычным диалогом.
 *
 * Вынесена, потому что на экране роликов таких поверхностей сразу три —
 * загрузка, правка и меню действий карточки, — а физика и способ закрытия у них
 * обязаны быть одни. Три копии этой рамки разъехались бы на первой же правке
 * отступа, и одна шторка в одном кабинете начала бы закрываться не так, как
 * соседняя. Жест утягивания берётся из общего `useSheetDrag` — того же, что
 * держит ящик «Ещё» в нижней панели и фильтры товаров.
 *
 * Шторка не размонтируется в закрытом виде, а уезжает вниз классом: жест
 * доводит её до края своим переходом и только потом зовёт `onClose`, а
 * размонтирование в этот момент обрубило бы движение на полпути.
 *
 * `dismissible: false` — для того времени, когда закрывать нельзя (идёт
 * заливка файла): гаснут разом крестик, Escape, нажатие по фону и жест. Одна
 * дверь, оставленная открытой, сводит остальные три на нет.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  title: string;
  /** Строка под заголовком. */
  subtitle?: string;
  /**
   * Кнопка «назад» слева от заголовка: шаг внутри шторки (из переписки к списку), а не
   * закрытие. Своя шапка внутри тела на телефоне — вторая строка над содержимым.
   */
  onBack?: () => void;
  /** Подпись кнопки «назад» для экранного диктора. */
  backLabel?: string;
  /** Закрывать ли вообще. По умолчанию да. */
  dismissible?: boolean;
  /**
   * Шире обычного на широком экране: 48rem вместо 32.
   *
   * Ровно для содержимого, которое в колонку не ложится, — таблица сравнения
   * «было/станет» в мастере импорта. На телефоне ничего не меняет: там шторка
   * и так во всю ширину.
   */
  wide?: boolean;
  /**
   * Полоса под заголовком, которая не прокручивается: строка поиска над
   * длинным списком.
   *
   * Нужна ровно там, где список длиннее экрана и ищут по нему же — заказы
   * клиента, выбор товара в заказ, выбор компании в админке. Отправить строку
   * поиска в прокручиваемое тело значило бы увезти её с экрана на второй
   * странице выдачи, то есть ровно тогда, когда ею и пользуются. Списку в
   * десяток строк она не нужна: там прокрутки нет вовсе.
   *
   * Стоит вне области перетаскивания: жест берётся за ручку и шапку, а здесь
   * лежит поле ввода, которое палец должен просто нажимать.
   */
  toolbar?: React.ReactNode;
  /** Подвал с кнопками. Липнет к низу, содержимое над ним прокручивается. */
  footer?: React.ReactNode;
  /**
   * Плавает над низом шторки поверх содержимого и не отнимает у него полосу
   * во всю ширину, как подвал: закрыто только то, что под самим элементом.
   * Нажатий не ловит. Содержимому нужен свой нижний отступ, чтобы последняя
   * строка выезжала из-под него.
   */
  floating?: React.ReactNode;
  /**
   * Встать под нижнюю панель кабинета, а не накрыть её.
   *
   * Обычная шторка накрывает панель вместе с затемнением. Шторка аккаунтов —
   * исключение: она выезжает из ящика «Ещё», то есть продолжает его, и панель
   * обязана остаться на месте, как остаётся над самим ящиком. Стоит шторка
   * так же, как ящик: во весь низ, с нижним отступом ростом с панель, а
   * таблетка плавает над её белым низом. Слои — между плавающими кнопками
   * страницы (`z-30`) и закрытой панелью (`z-40`); вопрос `ConfirmDialog`,
   * заданный из такой шторки, — обычная шторка и накрывает всё, панель тоже.
   */
  underNav?: boolean;
  /**
   * Шторка-экран: на телефоне во всю высоту до верхней безопасной зоны, а пока открыта
   * клавиатура — ровно над ней (`useKeyboardInset`).
   *
   * Для шторки, у которой поле ввода внизу и печатают в нём долго: чат по заявке. На
   * iPhone клавиатура не сжимает layout viewport, и без этого низ шторки с полем остаётся
   * под ней. Высота у шторки задана, поэтому содержимое заполняет её
   * (`h-[calc(100%+2rem)]` поверх отступов тела), и при клавиатуре сжимается оно, а не
   * уезжает поле. Обычным шторкам с формой это не нужно и включаться само не должно:
   * короткая форма во весь экран и прыгающая над клавиатурой хуже, чем есть.
   */
  followKeyboard?: boolean;
  /**
   * Только вместе с `followKeyboard`: на телефоне шторка встаёт на весь экран, от самого
   * верха, без зазора и скруглений, а безопасная зона уходит в отступ шапки. Выезжает так же
   * снизу. Для открытой переписки: зазор и ручка сверху — место, отнятое у сообщений.
   */
  fullScreen?: boolean;
  children: React.ReactNode;
};

/**
 * Замок прокрутки считается, а не ставится и снимается.
 *
 * Шторки бывают одна над другой: из меню действий спрашивают «удалить?», и
 * вопрос — такая же шторка (`ui/ConfirmDialog`). Верхняя, закрываясь, вернула
 * бы `overflow` странице, под которой ещё стоит нижняя, и список за ней поехал
 * бы. Счётчик снимает замок, только когда закрылась последняя.
 */
let openSheets = 0;

function lockBodyScroll() {
  openSheets += 1;
  document.body.style.overflow = "hidden";
  return () => {
    openSheets -= 1;
    if (openSheets === 0) document.body.style.overflow = "";
  };
}

export function BottomSheet({
  open,
  onClose,
  title,
  subtitle,
  onBack,
  backLabel = "Назад",
  dismissible = true,
  wide = false,
  toolbar,
  footer,
  floating,
  underNav = false,
  followKeyboard = false,
  fullScreen = false,
  children,
}: Props) {
  useKeyboardInset(open && followKeyboard);
  const panelRef = useRef<HTMLDivElement>(null);
  const scrimRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);

  const dragHandlers = useSheetDrag({
    open: open && dismissible,
    onDismiss: onClose,
    panelRef,
    scrimRef,
    scrollRef: bodyRef,
  });

  // Закрытая шторка — `inert`, открытая держит фокус внутри и возвращает его
  // на закрытии: `useDialogFocus`. Кнопка, которая должна получить фокус
  // первой (у подтверждения это «Отмена» на опасном вопросе), помечается
  // `data-autofocus`; без пометки фокус встаёт на саму панель.
  useDialogFocus(open, panelRef);

  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && dismissible) onClose();
    }
    document.addEventListener("keydown", onKeyDown);
    // Прокрутка под открытой шторкой уводила бы список из-под неё.
    const unlock = lockBodyScroll();
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      unlock();
    };
  }, [open, dismissible, onClose]);

  return (
    <>
      <div
        ref={scrimRef}
        onClick={dismissible ? onClose : undefined}
        aria-hidden="true"
        className={`fixed inset-x-0 top-0 bottom-[var(--vv-bottom)] ${
          underNav ? "z-[38]" : "z-40"
        } bg-black/50 backdrop-blur-sm transition-opacity duration-slow ${
          open ? "opacity-100" : "pointer-events-none opacity-0"
        }`}
      />

      {/* Низ — `var(--vv-bottom)`, поправка из `useViewportBottom`: в браузере на
         iPhone `fixed bottom: 0` попадает не в низ экрана, а в низ layout viewport,
         замеренного при видимых панелях браузера. Шторка обязана брать ту же
         поправку, что нижняя панель, иначе она встаёт на её место, а не на своё.
         Высота — в `svh` (малый viewport): `dvh` на iPhone ведёт себя как большой и
         обратно не сжимается, и шторка оказалась бы выше видимой области. */}
      {/* В списке перехода стоят и `transform`, и `translate`, и это не
          перестраховка. Закрытое положение задаёт класс `translate-y-full`, а
          он в Tailwind v4 пишет в самостоятельное свойство `translate` —
          `transform` там пуст. Со списком из одного `transform` анимировалась
          одна прозрачность: шторка не выезжала снизу, а проявлялась сразу на
          месте. `transform` в списке остаётся ради жеста: его обработчик
          пишет смещение пальца именно туда. */}
      {/* Закрытое положение на телефоне — «уехала вниз», на широком экране —
          «погасла на месте, чуть сдвинувшись»: диалог посреди экрана,
          уезжающий за нижний край, читается как другая поверхность.
          Вертикальное смещение задано в каждом состоянии целиком, а не общей
          частью в базовых классах: две утилиты одной оси на одном элементе
          спорят порядком в готовом CSS, а не порядком в строке. */}
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        aria-hidden={!open}
        inert={!open}
        tabIndex={-1}
        className={`fixed inset-x-0 outline-none ${
          followKeyboard && fullScreen
            ? // Во весь экран: верх — край экрана (или верх видимой области при клавиатуре),
              // безопасная зона внутри, в отступе шапки. Без клавиатуры высоты нет, и шторка
              // растянута между верхом и низом.
              "top-[var(--kb-top,0px)] bottom-[var(--vv-bottom)] h-[var(--kb-sheet-h)] max-h-none md:h-auto md:max-h-[86svh]"
            : followKeyboard
            ? // Верх — безопасная зона (а при клавиатуре ещё и верх видимой области), низ —
              // тот же, что у всех. С клавиатурой задана и высота: тогда `bottom` браузер
              // игнорирует, и шторка стоит ровно на видимой области. Без клавиатуры
              // переменной нет, `calc` недействителен, и высота — `auto` между верхом и низом.
              "top-[calc(var(--kb-top,0px)+max(env(safe-area-inset-top),0.5rem))] bottom-[var(--vv-bottom)] h-[calc(var(--kb-sheet-h)-max(env(safe-area-inset-top),0.5rem))] max-h-none md:h-auto md:max-h-[86svh]"
            : "bottom-[var(--vv-bottom)] max-h-[88svh]"
        } ${
          underNav ? "z-[39]" : "z-50"
        } flex flex-col ${fullScreen && followKeyboard ? "rounded-none" : "rounded-t-[20px]"} bg-white shadow-2xl transition-[transform,translate,opacity] duration-slow ease-sheet will-change-transform data-[drag]:transition-none md:inset-x-auto md:bottom-auto md:left-1/2 md:top-1/2 md:max-h-[86svh] md:-translate-x-1/2 md:rounded-2xl ${
          wide ? "md:w-[min(48rem,92vw)]" : "md:w-[min(32rem,92vw)]"
        } ${
          open
            ? "translate-y-0 opacity-100 md:-translate-y-1/2"
            : fullScreen && followKeyboard
              ? // Экран не проявляется, а едет снизу целиком: полупрозрачный, он показывал бы
                // шторку под собой сквозь сообщения.
                "pointer-events-none translate-y-full md:-translate-y-[46%] md:opacity-0"
              : "pointer-events-none translate-y-full opacity-0 md:-translate-y-[46%]"
        }`}
      >
        {/* Тянут за ручку и шапку: ниже прокручивается содержимое, и делить
            жест с ним пришлось бы вручную. */}
        <div
          {...dragHandlers}
          className="shrink-0 touch-none select-none md:touch-auto"
        >
          {fullScreen && followKeyboard ? (
            // Ручки во весь экран нет: тянуть вниз по-прежнему можно за шапку, а место сверху
            // отдано безопасной зоне.
            <div className="h-[env(safe-area-inset-top)] md:h-0" />
          ) : dismissible ? (
            // С клавиатурой (`kb-open`, только у `followKeyboard`) ручка и подзаголовок прячутся:
            // в Safari над клавиатурой ещё строка адреса, и место нужно переписке.
            <div
              className={`mx-auto mb-1 mt-2 h-1 w-9 rounded-full bg-gray-300 md:hidden ${
                followKeyboard ? "[.kb-open_&]:hidden" : ""
              }`}
            />
          ) : (
            <div className="h-3 md:h-0" />
          )}

          <header
            className={`flex items-start justify-between gap-3 border-b border-gray-100 px-4 pb-3 pt-1 md:px-6 md:py-5 ${
              followKeyboard ? "[.kb-open_&]:items-center [.kb-open_&]:py-1.5" : ""
            }`}
          >
            {onBack ? (
              <button
                type="button"
                onClick={onBack}
                aria-label={backLabel}
                className="-ml-2 flex size-9 shrink-0 items-center justify-center rounded-lg text-neutral-text transition-colors hover:bg-gray-100 pointer-coarse:size-11"
              >
                <Icon name="arrow_back" className="text-[22px]" />
              </button>
            ) : null}
            <div className="min-w-0 flex-1">
              <h2
                className={`text-[17px] font-bold leading-tight text-neutral-text md:text-lg ${
                  fullScreen && followKeyboard
                    ? "truncate"
                    : followKeyboard
                      ? "[.kb-open_&]:truncate"
                      : ""
                }`}
              >
                {title}
              </h2>
              {subtitle ? (
                <p
                  className={`mt-0.5 text-xs text-neutral-text-secondary ${
                    followKeyboard ? "[.kb-open_&]:hidden" : ""
                  }`}
                >
                  {subtitle}
                </p>
              ) : null}
            </div>
            {dismissible ? (
              <button
                type="button"
                onClick={onClose}
                aria-label="Закрыть"
                className="-mr-1 flex size-9 shrink-0 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-700 pointer-coarse:size-11"
              >
                {/* SVG, а не лигатура шрифта: шторка стоит в разметке и закрытой,
                    и шрифтовой значок внутри ещё не гидратированной границы
                    Suspense успевал получить `notranslate` от NoTranslateIcons —
                    React видел расхождение атрибутов. */}
                <Icon name="close" className="text-[22px]" />
              </button>
            ) : null}
          </header>
        </div>

        {toolbar ? (
          <div className="shrink-0 border-b border-gray-100 px-4 py-3 md:px-6">{toolbar}</div>
        ) : null}

        {/* Стоит в начале — жест вниз уводит саму шторку: `scrollRef`. */}
        <div
          ref={bodyRef}
          className="custom-scrollbar flex-1 overflow-y-auto overscroll-contain px-4 py-4 md:px-6 md:py-5"
        >
          {children}
        </div>

        {footer ? (
          <div
            className={`shrink-0 border-t border-gray-100 px-4 py-3 md:px-6 md:py-4 md:pb-4 ${
              underNav
                ? "pb-[calc(0.75rem+var(--nav-bar-space))]"
                : "pb-[calc(0.75rem+var(--safe-bottom))]"
            }`}
          >
            {footer}
          </div>
        ) : (
          <div
            className={`shrink-0 md:pb-0 ${
              underNav
                ? "pb-[calc(var(--nav-bar-space)+0.5rem)]"
                : followKeyboard
                  ? // Низ шторки-экрана отдан содержимому: поле чата само отодвигается от
                    // скруглённых углов (`ChatThread atScreenBottom`), второй отступ был бы щелью.
                    "pb-0"
                  : "pb-[var(--safe-bottom)]"
            }`}
          />
        )}

        {floating ? (
          <div
            aria-hidden="true"
            className={`pointer-events-none absolute inset-x-4 md:inset-x-6 md:bottom-4 ${
              underNav
                ? "bottom-[calc(0.75rem+var(--nav-bar-space))]"
                : "bottom-[calc(0.75rem+var(--safe-bottom))]"
            }`}
          >
            {floating}
          </div>
        ) : null}
      </div>
    </>
  );
}
