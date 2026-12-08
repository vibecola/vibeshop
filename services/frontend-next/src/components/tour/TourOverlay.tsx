"use client";

import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { Icon } from "@/components/icons";
import { motionMs } from "@/lib/motion";
import { tourContinueHref, type Tour, type TourStep } from "@/lib/tours";

import { type Box, boxOf, findTarget, radiusOf, runActions, sameBox, waitForTarget } from "./dom";

/**
 * Подсказка поверх живого экрана: затемнение с вырезом, карточка рядом с
 * целью, «Далее», «Назад» и «Пропустить».
 *
 * Показ не модальное окно с картинкой, а именно вырез в затемнении: человек
 * видит настоящую кнопку на настоящем месте, и запоминает место, а не рисунок.
 * Затемнение при этом не даёт нажать что-то ещё: на шаге с открытой панелью
 * случайное нажатие мимо закрыло бы её, и подсказка показывала бы пустоту.
 * Исключение одно: шаг с `interactive` открывает вырез для нажатия, и
 * нажатие на цель само ведёт дальше. Так «нажмите сюда» человек делает
 * руками, а не читает.
 *
 * Как это устроено:
 *
 * - **вырез** — блок на месте цели с огромной тенью вокруг (`box-shadow`
 *   на `200vmax`): внутри блока ничего не нарисовано, и сквозь него видно всё,
 *   что под ним, на любом слое. Вырез едет между шагами переходом, а не
 *   перерисовывается: связь «отсюда сюда» и есть смысл движения;
 * - **щит** — прозрачный слой во весь экран, который принимает нажатия вместо
 *   страницы. На шаге с `interactive` в нём дыра по форме цели
 *   (`clip-path: polygon(evenodd)`), и нажатия в дыре доходят до цели;
 * - **карточка** стоит у цели с той стороны, где есть место, на телефоне
 *   прижата к нижнему краю (или к верхнему, когда цель внизу, как нижняя
 *   панель). На телефоне плавающая карточка у цели не помещается почти
 *   никогда: ширины экрана хватает ровно на неё.
 *
 * Цель меряется каждый кадр, пока подсказка на экране: панели и ящики
 * открываются переходом, сайдбар меняет ширину, и вырез обязан идти за
 * целью, а не стоять там, где она была в момент замера. Один
 * `getBoundingClientRect` на кадр дешевле любого набора наблюдателей и
 * событий, которые всё равно не покрыли бы CSS-переход.
 *
 * Слои: `--z-tour` в `globals.css`, выше панели аккаунта. Нажатие по щиту и
 * карточке не доходит до документа (`stopPropagation` на `pointerdown`): панель
 * аккаунта закрывается по нажатию вне себя, а вся подсказка для неё «вне».
 * Escape перехватывается на захвате раньше панели и шторок и закрывает
 * подсказку, а не их: им Escape шлёт `after` шага, когда подсказка уже сняла
 * свой слушатель.
 */

type Props = {
  tour: Tour;
  /** Шаги этой раскладки, уже отфильтрованные `stepsFor`. Не пустой. */
  steps: TourStep[];
  onFinish: (outcome: "completed" | "skipped", step: number) => void;
  /** С какого шага начать: подсказка, продолженная на другой странице (`goTo`). */
  startIndex?: number;
};

/** Зазор между целью и краем выреза. */
const PAD = 6;
/** Зазор между вырезом и карточкой, и от карточки до края окна. */
const GAP = 14;
const EDGE = 12;
/** Ширина карточки на столе. На телефоне карточка во всю ширину минус края. */
const CARD_W = 336;
/** Больше шагов — полоски не рисуются: не помещаются рядом с кнопками. */
const MAX_STEP_DOTS = 4;
/** Телефон: та же граница, что у `usePhone` и нижней панели. */
const PHONE_QUERY = "(max-width: 767px)";

type Placement = "top" | "bottom" | "left" | "right";

type CardPos =
  | { mode: "float"; top: number; left: number; side: Placement; arrow: number }
  | { mode: "dock"; edge: "top" | "bottom" };

/** С какой стороны от цели поставить карточку на столе. */
function placeCard(
  hole: Box,
  card: { width: number; height: number },
  preferred: Placement | undefined,
  viewport: { width: number; height: number },
): CardPos {
  const fits: Record<Placement, boolean> = {
    right: hole.left + hole.width + GAP + card.width + EDGE <= viewport.width,
    left: hole.left - GAP - card.width - EDGE >= 0,
    bottom: hole.top + hole.height + GAP + card.height + EDGE <= viewport.height,
    top: hole.top - GAP - card.height - EDGE >= 0,
  };
  const order: Placement[] = preferred
    ? [preferred, "right", "bottom", "left", "top"]
    : ["right", "bottom", "left", "top"];
  const side = order.find((option) => fits[option]) ?? "bottom";

  const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);
  const centerX = hole.left + hole.width / 2;
  const centerY = hole.top + hole.height / 2;

  let top: number;
  let left: number;
  if (side === "right" || side === "left") {
    left = side === "right" ? hole.left + hole.width + GAP : hole.left - GAP - card.width;
    top = clamp(centerY - card.height / 2, EDGE, viewport.height - card.height - EDGE);
    // Стрелка смотрит на центр цели, но не выходит за скруглённый угол.
    const arrow = clamp(centerY - top, 20, card.height - 20);
    return { mode: "float", top, left, side, arrow };
  }
  top = side === "bottom" ? hole.top + hole.height + GAP : hole.top - GAP - card.height;
  left = clamp(centerX - card.width / 2, EDGE, viewport.width - card.width - EDGE);
  const arrow = clamp(centerX - left, 20, card.width - 20);
  return { mode: "float", top, left, side, arrow };
}

export function TourOverlay({ tour, steps, onFinish, startIndex = 0 }: Props) {
  const [index, setIndex] = useState(startIndex);
  const [hole, setHole] = useState<Box | null>(null);
  const [radius, setRadius] = useState(8);
  const [phone, setPhone] = useState(false);
  const [cardSize, setCardSize] = useState({ width: CARD_W, height: 180 });
  const [viewport, setViewport] = useState({ width: 0, height: 0 });
  // Первая цель найдена (или не нашлась за отведённое время): до этого
  // карточку не рисуем, иначе она въезжала бы снизу и тут же прыгала к цели.
  const [ready, setReady] = useState(false);
  // Внизу стоит нижняя панель: прижатая к низу карточка встаёт над ней.
  const [navBelow, setNavBelow] = useState(false);
  // Цель ещё не найдена или уже пропала: карточка внизу, без выреза.
  const targetRef = useRef<HTMLElement | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const finished = useRef(false);
  // На каком шаге уже выполнили `before`: в StrictMode эффект монтирования
  // идёт дважды до первой отрисовки, и второй `click` закрыл бы только что
  // открытую панель.
  const enteredStep = useRef(-1);
  // Кто был в фокусе до подсказки: туда он и вернётся после неё.
  const opener = useRef<HTMLElement | null>(null);
  const titleId = useId();
  const bodyId = useId();

  const step = steps[index];
  const last = index === steps.length - 1;

  const finish = useCallback(
    (outcome: "completed" | "skipped") => {
      if (finished.current) return;
      finished.current = true;
      onFinish(outcome, index);
    },
    [index, onFinish],
  );

  // Уход с шага: `after` только при смене группы или в конце.
  const go = useCallback(
    (next: number) => {
      const current = steps[index];
      if (next < 0 || next >= steps.length) {
        runActions(current.after);
        finish(next >= steps.length ? "completed" : "skipped");
        return;
      }
      const target = steps[next];
      if (current.goTo && next > index) {
        // Дальше подсказка идёт на другой странице: полная загрузка, там она продолжится.
        runActions(current.after);
        finished.current = true;
        window.location.assign(tourContinueHref(current.goTo, tour.id, target.target));
        return;
      }
      if (!current.group || current.group !== target.group) runActions(current.after);
      setIndex(next);
    },
    [finish, index, steps, tour.id],
  );

  const skip = useCallback(() => {
    runActions(steps[index].after);
    finish("skipped");
  }, [finish, index, steps]);

  // Раскладка и окно. Телефон решает, плавает карточка или прижата к краю.
  useLayoutEffect(() => {
    const media = window.matchMedia(PHONE_QUERY);
    const sync = () => {
      setPhone(media.matches);
      setViewport({ width: window.innerWidth, height: window.innerHeight });
      setNavBelow(findTarget("nav-more") !== null);
    };
    sync();
    media.addEventListener("change", sync);
    window.addEventListener("resize", sync);
    return () => {
      media.removeEventListener("change", sync);
      window.removeEventListener("resize", sync);
    };
  }, []);

  // Вход на шаг: выполнить `before`, дождаться цели, подвести её в кадр.
  useEffect(() => {
    // Только `before` выполняется один раз. Ожидание цели идёт при каждом
    // запуске: очистка отменила предыдущее, и без нового карточка не появится.
    if (enteredStep.current !== index) {
      enteredStep.current = index;
      runActions(step.before);
    }
    let cancelled = false;
    targetRef.current = null;
    void waitForTarget(step.target).then((el) => {
      if (cancelled) return;
      setReady(true);
      if (!el) {
        // Цели нет: карточка без выреза лучше, чем подсказка, которая молча
        // пропала. Текст всё равно говорит, что и где.
        setHole(null);
        return;
      }
      targetRef.current = el;
      setRadius(radiusOf(el) + PAD);
      // `nearest`: вложенный скроллер (сайдбар) подвинется, а `<main>` под
      // ним не прыгнет к центру.
      el.scrollIntoView({ block: step.scroll ?? "nearest", inline: "nearest" });
    });
    return () => {
      cancelled = true;
    };
  }, [index, step]);

  // Замер цели каждый кадр, пока подсказка на экране.
  useEffect(() => {
    let frame = 0;
    let lastBox: Box | null = null;
    const tick = () => {
      const el = targetRef.current;
      const next = el && el.isConnected ? boxOf(el) : null;
      if (!sameBox(next, lastBox)) {
        lastBox = next;
        setHole(next);
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, []);

  // Размер карточки: содержимое разной длины, а место выбирается по нему.
  useLayoutEffect(() => {
    const card = cardRef.current;
    if (!card) return;
    const measure = () => setCardSize({ width: card.offsetWidth, height: card.offsetHeight });
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(card);
    return () => observer.disconnect();
  }, [index, ready]);

  // Клавиатура: на захвате, раньше панелей и шторок. Синтетические Escape от
  // `after` шага пропускаем: они адресованы панели, а не подсказке.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!event.isTrusted) return;
      if (event.key === "Escape") {
        event.stopPropagation();
        event.preventDefault();
        skip();
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        go(index + 1);
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        if (index > 0) go(index - 1);
      } else if (event.key === "Tab") {
        // Фокус ходит по кругу внутри карточки: за ней затемнение.
        const card = cardRef.current;
        if (!card) return;
        const focusable = Array.from(
          card.querySelectorAll<HTMLElement>("button:not([disabled]), a[href]"),
        );
        if (focusable.length === 0) return;
        const first = focusable[0];
        const lastEl = focusable[focusable.length - 1];
        const active = document.activeElement;
        if (!card.contains(active)) {
          event.preventDefault();
          first.focus();
        } else if (event.shiftKey && active === first) {
          event.preventDefault();
          lastEl.focus();
        } else if (!event.shiftKey && active === lastEl) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [go, index, skip]);

  // Фокус на главной кнопке шага; после подсказки вернуть его туда, откуда
  // взяли. Кнопку ищем, когда карточка уже нарисована (`ready`).
  useEffect(() => {
    opener.current = document.activeElement as HTMLElement | null;
    return () => {
      opener.current?.focus?.({ preventScroll: true });
    };
  }, []);
  useEffect(() => {
    if (!ready) return;
    cardRef.current
      ?.querySelector<HTMLElement>("[data-tour-primary]")
      ?.focus({ preventScroll: true });
  }, [index, ready]);

  // Нажатие на цель сквозь дыру в щите ведёт дальше. Слушаем на документе на
  // захвате: цель сама обработает нажатие как обычно, а мы переступим шаг
  // через кадр, когда её панель уже начала открываться.
  useEffect(() => {
    if (!step.interactive) return;
    const onClick = (event: MouseEvent) => {
      const el = targetRef.current;
      if (!el || !(event.target instanceof Node) || !el.contains(event.target)) return;
      window.setTimeout(() => go(index + 1), motionMs("fast"));
    };
    document.addEventListener("click", onClick, true);
    return () => document.removeEventListener("click", onClick, true);
  }, [go, index, step.interactive]);

  // Где стоит карточка.
  const cut: Box | null = hole
    ? {
        top: hole.top - PAD,
        left: hole.left - PAD,
        width: hole.width + PAD * 2,
        height: hole.height + PAD * 2,
      }
    : null;

  let pos: CardPos;
  if (phone) {
    const centerY = cut ? cut.top + cut.height / 2 : 0;
    pos = {
      mode: "dock",
      edge: cut && centerY > viewport.height * 0.55 ? "top" : "bottom",
    };
  } else if (cut && viewport.width > 0) {
    pos = placeCard(cut, cardSize, step.placement, viewport);
  } else {
    pos = { mode: "dock", edge: "bottom" };
  }

  // Дыра в щите на интерактивном шаге: клик в ней доходит до цели.
  const shieldClip =
    step.interactive && cut
      ? `polygon(evenodd, 0 0, 100% 0, 100% 100%, 0 100%, 0 0, ${cut.left}px ${cut.top}px, ${cut.left}px ${cut.top + cut.height}px, ${cut.left + cut.width}px ${cut.top + cut.height}px, ${cut.left + cut.width}px ${cut.top}px, ${cut.left}px ${cut.top}px)`
      : undefined;

  const stop = (event: React.SyntheticEvent) => event.stopPropagation();

  // Низ прижатой карточки: над нижней панелью, если она есть, иначе над
  // безопасной зоной; в обоих случаях с поправкой `--vv-bottom`, той же, что
  // у панели и шторок (`useViewportBottom`).
  const dockBottom = navBelow
    ? "calc(var(--nav-bar-space) + var(--vv-bottom) + 0.75rem)"
    : "calc(var(--safe-bottom) + var(--vv-bottom) + 0.75rem)";

  const cardStyle: React.CSSProperties =
    pos.mode === "float"
      ? { top: pos.top, left: pos.left, width: CARD_W }
      : pos.edge === "top"
        ? {
            top: "calc(env(safe-area-inset-top, 0px) + 0.75rem)",
            left: EDGE,
            right: EDGE,
          }
        : { bottom: dockBottom, left: EDGE, right: EDGE };

  const arrowStyle: React.CSSProperties | null =
    pos.mode === "float"
      ? pos.side === "right"
        ? { left: -6, top: pos.arrow - 6 }
        : pos.side === "left"
          ? { right: -6, top: pos.arrow - 6 }
          : pos.side === "bottom"
            ? { top: -6, left: pos.arrow - 6 }
            : { bottom: -6, left: pos.arrow - 6 }
      : null;

  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby={bodyId}
      data-tour-overlay={tour.id}
      className="fixed inset-0 z-[var(--z-tour)]"
      onPointerDown={stop}
      onClick={stop}
    >
      {/* Щит: принимает нажатия вместо страницы. Прозрачный: затемнение
          рисует вырез своей тенью, и рисовать его дважды незачем. На
          интерактивном шаге в щите дыра по цели. */}
      <div
        aria-hidden="true"
        className="absolute inset-0 touch-none"
        style={shieldClip ? { clipPath: shieldClip } : undefined}
      />

      {/* Вырез. Тень на 200vmax накрывает окно целиком при любом положении
          блока; внутри блока не нарисовано ничего, и цель видна как есть.
          Без цели блок нулевой в центре: затемнение остаётся, выреза нет. */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute transition-[top,left,width,height,border-radius,opacity] duration-slow ease-settle starting:opacity-0"
        style={{
          top: cut ? cut.top : viewport.height / 2,
          left: cut ? cut.left : viewport.width / 2,
          width: cut ? cut.width : 0,
          height: cut ? cut.height : 0,
          borderRadius: radius,
          boxShadow: "0 0 0 200vmax rgba(17, 20, 24, 0.62)",
        }}
      >
        {/* Пульс по контуру выреза: «смотрите сюда». Один контур, а не два,
            и только пока цель на месте. Кадры в globals.css. */}
        {cut ? (
          <span className="tour-pulse absolute inset-0" style={{ borderRadius: radius }} />
        ) : null}
      </div>

      {/* Карточка. Переезжает между шагами переходом; содержимое меняется
          ключом, чтобы новый текст въезжал через `@starting-style`. До первой
          найденной цели не рисуется вовсе. */}
      {ready ? (
        <div
          ref={cardRef}
          className={`absolute flex flex-col rounded-2xl bg-white p-4 shadow-[0_16px_48px_rgba(17,20,24,0.28),0_2px_8px_rgba(17,20,24,0.08)] transition-[top,left,right,bottom,opacity,translate,scale] duration-slow ease-settle starting:translate-y-2 starting:scale-[0.98] starting:opacity-0 md:p-5 ${
            pos.mode === "dock" ? "max-w-[30rem] md:mx-auto" : ""
          }`}
          style={cardStyle}
        >
          {arrowStyle ? (
            <span
              aria-hidden="true"
              className="absolute size-3 rotate-45 bg-white"
              style={arrowStyle}
            />
          ) : null}

          <div
            key={index}
            className="flex flex-col gap-3 starting:opacity-0 starting:translate-y-1 transition-[opacity,translate] duration-base ease-settle"
          >
            <div className="flex items-center justify-between gap-3">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-primary/10 px-2.5 py-1 text-[11px] font-bold uppercase tracking-[0.08em] text-primary">
                <Icon name="star_shine" className="text-[14px]" />
                Что нового
              </span>
              <span className="text-xs font-semibold tabular-nums text-neutral-text-secondary">
                {index + 1} из {steps.length}
              </span>
            </div>

            <div className="flex flex-col gap-1">
              <h2 id={titleId} className="text-[16px] font-bold leading-snug text-neutral-text">
                {step.title}
              </h2>
              <p id={bodyId} className="text-sm leading-relaxed text-neutral-text-secondary">
                {step.body}
              </p>
            </div>
          </div>

          <div className="mt-4 flex items-center gap-2">
            {/* Полоски шагов: пройденные и текущий в цвет, остальные серые. Шагов много:
                полоски вместе с «Пропустить», «Назад» и «Далее» не влезали в карточку, и
                «Далее» вылезала за край. Номер «N из M» и так стоит наверху. */}
            <div className="flex min-w-0 items-center gap-1" aria-hidden="true">
              {(steps.length > MAX_STEP_DOTS ? [] : steps).map((_, i) => (
                <span
                  key={i}
                  className={`h-1.5 rounded-full transition-[width,background-color] duration-base ease-settle ${
                    i === index
                      ? "w-4 bg-primary"
                      : i < index
                        ? "w-1.5 bg-primary/50"
                        : "w-1.5 bg-gray-200"
                  }`}
                />
              ))}
            </div>

            <div className="ml-auto flex shrink-0 items-center gap-1.5">
              {last ? null : (
                <button
                  type="button"
                  onClick={skip}
                  className="rounded-lg px-2.5 py-2 text-[13px] font-semibold text-neutral-text-secondary outline-none transition-[background-color,color,scale] duration-fast ease-settle focus-visible:ring-2 focus-visible:ring-primary/40 hover:bg-gray-100 hover:text-neutral-text active:scale-[0.98]"
                >
                  Пропустить
                </button>
              )}
              {index > 0 ? (
                <button
                  type="button"
                  onClick={() => go(index - 1)}
                  aria-label="Назад"
                  className="flex size-9 items-center justify-center rounded-lg border border-gray-200 text-neutral-text-secondary outline-none transition-[background-color,color,scale] duration-fast ease-settle focus-visible:ring-2 focus-visible:ring-primary/40 hover:bg-gray-50 hover:text-neutral-text active:scale-[0.98]"
                >
                  <Icon name="arrow_back" className="text-[18px]" />
                </button>
              ) : null}
              <button
                type="button"
                data-tour-primary=""
                onClick={() => go(index + 1)}
                className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-primary px-3.5 text-[13px] font-bold text-white outline-none transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark focus-visible:ring-2 focus-visible:ring-primary/40 focus-visible:ring-offset-2 active:scale-[0.98]"
              >
                {last ? "Понятно" : "Далее"}
                {last ? (
                  <Icon name="check" className="text-[16px]" />
                ) : (
                  <Icon name="arrow_forward" className="text-[16px]" />
                )}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>,
    document.body,
  );
}
