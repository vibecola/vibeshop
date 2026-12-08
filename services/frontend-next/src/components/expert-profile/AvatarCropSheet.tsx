"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { normalizeImageOrientation } from "@/lib/image-orientation";

/**
 * Обрезка портрета: круглое окошко, снимок под пальцем, кружок 640×640 на выходе.
 *
 * **Почему не Croppie.** Оригинал звал вендора из `/static/js/croppie.min.js`
 * вместе с его же CSS. Тащить его сюда из npm означало бы: пакет времён jQuery
 * без единого релиза с 2019 года в бандле страницы; его таблицу стилей рядом с
 * Tailwind (ровно та причина, по которой `globals.css` намеренно не
 * подключает готовые `/static/css/*` — правила одной специфичности спорят
 * порядком тегов в `<head>`); и его модель жеста, где палец двигает картинку
 * не один в один, а через ползунок масштаба. Здесь всего два действия —
 * подвинуть и приблизить, — и они укладываются в сотню строк на Pointer Events
 * и `drawImage`. Правило сервиса «вендор ставится только вместе со своей
 * страницей» в эту сторону и работает: страница есть, а вендор ей не нужен.
 *
 * Что делает жест, и почему именно так:
 *
 *  • **снимок едет ровно за пальцем** — `setPointerCapture`, смещение
 *    считается от точки, за которую взяли, а не от центра картинки. Прыжок к
 *    центру на первом касании ломает ощущение, что двигают саму фотографию;
 *  • **щипок двумя пальцами держит середину жеста на месте** — иначе
 *    приближение уводит снимок в сторону, и приходится ловить его заново;
 *  • **за краем есть сопротивление, а не стена.** Портрет обязан закрывать
 *    окошко целиком, то есть край — настоящая граница. Но упор в стену
 *    читается как «залипло»; резинка по формуле Apple говорит «дальше
 *    ничего нет» и отпускает снимок обратно за 220 мс.
 *
 * EXIF-поворот запекается в пиксели ДО показа (`normalizeImageOrientation`), а
 * не после. Иначе браузер показывает снимок с телефона правильно, а `canvas`
 * читает те же байты без поворота: человек обрезает лицо, а на сайт уезжает
 * ухо. По этой же причине на сервер уходит именно нормализованный файл.
 */

const MAX_SCALE = 4;
/** Затемнение снаружи круга: внутри маска прозрачна, значит фон туда не ляжет. */
const CIRCLE_MASK =
  "radial-gradient(circle at center, transparent 49.5%, black 50%)";
/** Насколько снимок вообще пускают за край: дальше резинка почти не тянется. */
const RUBBER = 0.55;

type Props = {
  /** Выбранный файл. `null` — шторка закрыта. */
  file: File | null;
  onCancel: () => void;
  onApply: (original: File, thumbnail: Blob) => void;
};

type Point = { x: number; y: number };

export function AvatarCropSheet({ file, onCancel, onApply }: Props) {
  const frameRef = useRef<HTMLDivElement>(null);
  const imageRef = useRef<HTMLImageElement>(null);

  const [source, setSource] = useState<{ file: File; url: string } | null>(null);
  const [natural, setNatural] = useState<{ width: number; height: number } | null>(null);
  const [frame, setFrame] = useState(0);
  const [scale, setScale] = useState(1);
  const [offset, setOffset] = useState<Point>({ x: 0, y: 0 });
  const [settling, setSettling] = useState(false);
  const [busy, setBusy] = useState(false);

  // Поворот запекается один раз на файл: перекодирование снимка с телефона
  // занимает доли секунды, и повторять его на каждый кадр жеста нельзя.
  useEffect(() => {
    if (!file) {
      setSource(null);
      setNatural(null);
      return;
    }
    let alive = true;
    let created: string | null = null;
    setBusy(true);
    void (async () => {
      const prepared = await normalizeImageOrientation(file).catch(() => file);
      if (!alive) return;
      created = URL.createObjectURL(prepared);
      // Размер прежнего снимка сбрасывается вместе с ним: иначе один кадр
      // новая фотография показывается в пропорциях старой.
      setNatural(null);
      setSource({ file: prepared, url: created });
      setScale(1);
      setOffset({ x: 0, y: 0 });
      setBusy(false);
    })();
    return () => {
      alive = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [file]);

  // Сторона окошка — замер, а не число: она задана в классах (`max-w`,
  // `aspect-square`), и вторая запись той же величины здесь разошлась бы с
  // разметкой на первой правке ширины шторки.
  useEffect(() => {
    const element = frameRef.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      setFrame(Math.round(entry.contentRect.width));
    });
    observer.observe(element);
    setFrame(Math.round(element.getBoundingClientRect().width));
    return () => observer.disconnect();
  }, [source]);

  // Размер снимка при `scale = 1`: короткая сторона ровно закрывает окошко.
  const base = natural && frame
    ? natural.width / natural.height > 1
      ? { width: (frame * natural.width) / natural.height, height: frame }
      : { width: frame, height: (frame * natural.height) / natural.width }
    : null;

  /** Насколько снимок можно увести по оси, не открыв край окошка. */
  const limit = useCallback(
    (axis: "x" | "y", currentScale: number): number => {
      if (!base || !frame) return 0;
      const size = (axis === "x" ? base.width : base.height) * currentScale;
      return Math.max(0, (size - frame) / 2);
    },
    [base, frame],
  );

  const clamp = useCallback(
    (point: Point, currentScale: number): Point => {
      const bx = limit("x", currentScale);
      const by = limit("y", currentScale);
      return {
        x: Math.max(-bx, Math.min(bx, point.x)),
        y: Math.max(-by, Math.min(by, point.y)),
      };
    },
    [limit],
  );

  // ─── Жест ─────────────────────────────────────────────────────

  const gesture = useRef<{
    pointers: Map<number, Point>;
    startOffset: Point;
    startScale: number;
    startDistance: number;
    startCenter: Point;
  }>({
    pointers: new Map(),
    startOffset: { x: 0, y: 0 },
    startScale: 1,
    startDistance: 0,
    startCenter: { x: 0, y: 0 },
  });

  function pointsCenter(points: Point[]): Point {
    const sum = points.reduce((acc, point) => ({ x: acc.x + point.x, y: acc.y + point.y }), {
      x: 0,
      y: 0,
    });
    return { x: sum.x / points.length, y: sum.y / points.length };
  }

  function beginGesture() {
    const points = [...gesture.current.pointers.values()];
    gesture.current.startOffset = offset;
    gesture.current.startScale = scale;
    gesture.current.startCenter = pointsCenter(points);
    gesture.current.startDistance =
      points.length > 1 ? Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y) : 0;
  }

  function onPointerDown(event: React.PointerEvent<HTMLDivElement>) {
    if (!base) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    gesture.current.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    setSettling(false);
    beginGesture();
  }

  function onPointerMove(event: React.PointerEvent<HTMLDivElement>) {
    const state = gesture.current;
    if (!state.pointers.has(event.pointerId) || !base) return;
    state.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });

    const points = [...state.pointers.values()];
    const center = pointsCenter(points);

    let nextScale = state.startScale;
    if (points.length > 1 && state.startDistance > 0) {
      const distance = Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y);
      nextScale = clampScale(state.startScale * (distance / state.startDistance));
    }

    // Середина жеста остаётся на том же месте снимка: смещение пересчитывается
    // относительно неё, а не относительно центра окошка.
    const ratio = nextScale / state.startScale;
    const moved = {
      x: center.x - state.startCenter.x,
      y: center.y - state.startCenter.y,
    };
    const raw = {
      x: state.startOffset.x * ratio + moved.x,
      y: state.startOffset.y * ratio + moved.y,
    };

    setScale(nextScale);
    setOffset(withRubber(raw, nextScale));
  }

  function endPointer(event: React.PointerEvent<HTMLDivElement>) {
    const state = gesture.current;
    if (!state.pointers.delete(event.pointerId)) return;
    if (state.pointers.size > 0) {
      // Второй палец убрали, первый остался: жест начинается заново от текущего
      // положения, иначе снимок прыгает на разницу между пальцами.
      beginGesture();
      return;
    }
    setSettling(true);
    setOffset((current) => clamp(current, scale));
  }

  function clampScale(value: number): number {
    return Math.max(1, Math.min(MAX_SCALE, value));
  }

  /**
   * Сопротивление за краем по формуле Apple: чем дальше тянут, тем меньше
   * снимок идёт за пальцем. За краем окошка пустота, показывать её нельзя, но и
   * останавливать палец стеной — значит сообщить «сломалось», а не «дальше
   * ничего нет».
   */
  function withRubber(point: Point, currentScale: number): Point {
    const damp = (value: number, bound: number, dimension: number): number => {
      if (Math.abs(value) <= bound) return value;
      const overshoot = Math.abs(value) - bound;
      const damped = (overshoot * dimension * RUBBER) / (dimension + RUBBER * overshoot);
      return Math.sign(value) * (bound + damped);
    };
    return {
      x: damp(point.x, limit("x", currentScale), frame || 1),
      y: damp(point.y, limit("y", currentScale), frame || 1),
    };
  }

  /** Приближение колесом и ползунком: середина окошка остаётся на месте. */
  function zoomTo(next: number) {
    const value = clampScale(next);
    const ratio = value / scale;
    // Без перехода: ползунок и колесо — то же прямое управление, что и палец,
    // и догоняющая анимация здесь читается как подтормаживание.
    setSettling(false);
    setScale(value);
    setOffset((current) => clamp({ x: current.x * ratio, y: current.y * ratio }, value));
  }

  function onWheel(event: React.WheelEvent<HTMLDivElement>) {
    if (!base) return;
    zoomTo(scale * (event.deltaY < 0 ? 1.12 : 1 / 1.12));
  }

  // ─── Результат ────────────────────────────────────────────────

  async function apply() {
    if (!source || !natural || !base || !frame) return;
    setBusy(true);
    try {
      const canvas = document.createElement("canvas");
      canvas.width = 640;
      canvas.height = 640;
      const ctx = canvas.getContext("2d");
      if (!ctx) throw new Error("canvas");

      // Из координат окошка в пиксели снимка: левый верхний угол видимой части
      // и её размер. Кружок не вырезаем — на выходе квадрат, как и у croppie с
      // `circle: false`: круглым портрет делает вёрстка, а вырезанный круг
      // нельзя было бы показать на светлом фоне без белых углов.
      const shown = { width: base.width * scale, height: base.height * scale };
      const perPixel = natural.width / shown.width;
      const left = frame / 2 + offset.x - shown.width / 2;
      const top = frame / 2 + offset.y - shown.height / 2;

      const side = frame * perPixel;
      // Окно обрезки прижимается к границам снимка: округление в паре
      // «смещение — масштаб» иначе вылезает за край на доли пикселя, и
      // `drawImage` дорисовывает прозрачную полосу по краю кружка.
      const sx = Math.min(Math.max(0, -left * perPixel), Math.max(0, natural.width - side));
      const sy = Math.min(Math.max(0, -top * perPixel), Math.max(0, natural.height - side));

      ctx.drawImage(
        imageRef.current as HTMLImageElement,
        sx,
        sy,
        side,
        side,
        0,
        0,
        640,
        640,
      );

      const blob = await new Promise<Blob | null>((resolve) =>
        canvas.toBlob(resolve, "image/png"),
      );
      if (!blob) throw new Error("blob");
      onApply(source.file, blob);
    } catch {
      // Единственная причина сюда попасть — снимок, который браузер отказался
      // рисовать. Шторку не закрываем: человек видит своё фото и может
      // попробовать другое.
      setBusy(false);
      return;
    }
    setBusy(false);
  }

  return (
    <BottomSheet
      open={!!file}
      onClose={onCancel}
      dismissible={!busy}
      title="Кадр для профиля"
      subtitle="Двигайте и приближайте: в круг попадёт то, что видно."
      footer={
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={onCancel}
            disabled={busy}
            className="h-12 flex-1 rounded-xl border border-gray-200 bg-white text-[15px] font-bold text-neutral-text transition-transform duration-fast ease-out active:scale-[0.98] disabled:opacity-50 md:hover:bg-gray-50"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={apply}
            disabled={busy || !base}
            className="h-12 flex-1 rounded-xl bg-primary text-[15px] font-bold text-white shadow-sm transition-transform duration-fast ease-out active:scale-[0.98] disabled:opacity-60 md:hover:bg-blue-600"
          >
            Готово
          </button>
        </div>
      }
    >
      <div className="flex flex-col items-center gap-4">
        <div
          ref={frameRef}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={endPointer}
          onPointerCancel={endPointer}
          onWheel={onWheel}
          // `touch-none`: без него прокрутка страницы забирает жест себе, и
          // снимок дёргается вместе со шторкой.
          className="relative aspect-square w-full max-w-[288px] cursor-grab touch-none select-none overflow-hidden rounded-2xl bg-neutral-900 active:cursor-grabbing"
        >
          {source ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              ref={imageRef}
              src={source.url}
              alt=""
              draggable={false}
              onLoad={(event) => {
                const target = event.currentTarget;
                setNatural({ width: target.naturalWidth, height: target.naturalHeight });
              }}
              style={
                base
                  ? {
                      width: base.width,
                      height: base.height,
                      transform: `translate3d(calc(-50% + ${offset.x}px), calc(-50% + ${offset.y}px), 0) scale(${scale})`,
                    }
                  : { opacity: 0 }
              }
              className={`absolute left-1/2 top-1/2 max-w-none origin-center will-change-transform ${
                settling
                  ? "transition-transform duration-base ease-settle"
                  : ""
              }`}
            />
          ) : null}

          {/* Круг — подсказка, а не рамка обрезки: сохраняется квадрат, а
              круглым портрет делают карточки. Затемнение снаружи показывает,
              что именно останется, не отбирая у снимка углы. */}
          <div
            aria-hidden="true"
            // Маска задана стилем, а не утилитой Tailwind: Safari до 15.4 знает
            // только `-webkit-mask-image`, и без него затемнение накрыло бы
            // снимок целиком — вместе с тем, что человек выбирает.
            style={{ maskImage: CIRCLE_MASK, WebkitMaskImage: CIRCLE_MASK }}
            className="pointer-events-none absolute inset-0 rounded-2xl bg-black/55"
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 rounded-full border border-white/70"
          />

          {busy ? (
            <div className="absolute inset-0 flex items-center justify-center bg-black/40">
              <Icon name="progress_activity" className="animate-spin text-3xl text-white" />
            </div>
          ) : null}
        </div>

        {/* Ползунок — не украшение: щипок двумя пальцами есть только на
            сенсорном экране, колесо — только у мыши, а приближать нужно всем.
            Он же делает шаг предсказуемым для клавиатуры. */}
        <div className="flex w-full max-w-[288px] items-center gap-3">
          <Icon name="person" className="shrink-0 text-base text-gray-400" />
          <input
            type="range"
            min={1}
            max={MAX_SCALE}
            step={0.01}
            value={scale}
            aria-label="Приближение"
            onChange={(event) => zoomTo(Number(event.target.value))}
            className="h-11 min-w-0 flex-1 accent-primary"
          />
          <Icon name="zoom_in" className="shrink-0 text-xl text-gray-400" />
        </div>
      </div>
    </BottomSheet>
  );
}
