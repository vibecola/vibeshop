"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { useDialogFocus } from "@/components/cabinet/useDialogFocus";
import { useOverlayExit } from "@/components/cabinet/useOverlayExit";
import { Icon } from "@/components/icons";

/**
 * Просмотр фотографии во весь экран — порт блока photo-viewer из projects.html.
 *
 * Показывает то, что дали: список адресов и позицию в нём. Свои картинки он не
 * знает, поэтому одна и та же обёртка обслуживает и фотографии, и планировки —
 * в оригинале это был один div на странице, которому каждый раздел подсовывал
 * свой массив.
 *
 * Прокрутка страницы под лайтбоксом отключается: без этого колесо мыши уводит
 * документ, а вернувшись, человек оказывается не там, где открывал.
 *
 * Пальцем: фото едет за ним, вбок листает, вниз закрывает (фон светлеет по ходу).
 * Порог — четверть ширины для листания и 120 px для закрытия; не дотянул — фото
 * возвращается на место. Мышь свайпа не ведёт: у неё стрелки и клавиши.
 *
 * Рисуется порталом в `body`: предок со сдвигом (`translate`, карточка шага
 * мастера) делает `fixed` отсчитанным от себя, и просмотр сжимался до карточки.
 */

const SWIPE_STEP = 0.25;
const SWIPE_CLOSE_PX = 120;

/**
 * Открыт ли просмотр, решает наличие состояния, а не условие у вызывающего.
 *
 * Раньше оба редактора писали `{lightbox ? <Lightbox .../> : null}`, то есть
 * снимали узел сами — и уход анимировать было нечем, сколько бы классов ни
 * стояло внутри. Теперь просмотр стоит в разметке всегда и досматривает своё
 * закрытие сам, через общий `useOverlayExit`.
 */
type LightboxState = { images: string[]; index: number };

type Props = {
  /** `null` — просмотр закрыт. Вызывающий больше ничего не прячет. */
  state: LightboxState | null;
  onIndexChange: (index: number) => void;
  onClose: () => void;
};

export function Lightbox({ state, onIndexChange, onClose }: Props) {
  // Во время ухода проп уже пуст, а показывать что-то надо: хук отдаёт
  // последнее непустое значение ровно на длительность движения.
  const { content, open } = useOverlayExit(state);
  const panelRef = useRef<HTMLDivElement>(null);
  useDialogFocus(open, panelRef);
  const images = content?.images ?? [];
  const index = content?.index ?? 0;
  const many = images.length > 1;
  // Сдвиг фото за пальцем; `axis` фиксируется по первым пикселям жеста.
  const [drag, setDrag] = useState<{ x: number; y: number } | null>(null);
  const gesture = useRef<{ id: number; x: number; y: number; axis: "x" | "y" | null } | null>(null);

  const step = useCallback(
    (delta: number) => {
      if (images.length < 2) return;
      onIndexChange((index + delta + images.length) % images.length);
    },
    [images.length, index, onIndexChange],
  );

  useEffect(() => {
    // Пока просмотр закрыт, ни клавиши, ни замок прокрутки ему не нужны: узел
    // теперь стоит в разметке всегда, и без этой проверки страница под ним
    // перестала бы прокручиваться навсегда.
    if (!open) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
      else if (event.key === "ArrowLeft") step(-1);
      else if (event.key === "ArrowRight") step(1);
    }
    document.addEventListener("keydown", onKey);
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = previous;
    };
  }, [open, onClose, step]);

  useEffect(() => {
    if (!open) setDrag(null);
  }, [open]);

  if (!images.length || typeof document === "undefined") return null;

  const onPointerDown = (event: React.PointerEvent) => {
    if (event.pointerType === "mouse" || (event.target as Element).closest("button")) return;
    gesture.current = { id: event.pointerId, x: event.clientX, y: event.clientY, axis: null };
  };
  const onPointerMove = (event: React.PointerEvent) => {
    const g = gesture.current;
    if (!g || g.id !== event.pointerId) return;
    const dx = event.clientX - g.x;
    const dy = event.clientY - g.y;
    if (!g.axis) {
      if (Math.hypot(dx, dy) < 8) return;
      g.axis = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
    }
    // Вверх фото не тянется: закрывает только движение вниз.
    setDrag(g.axis === "x" ? { x: many ? dx : dx * 0.2, y: 0 } : { x: 0, y: Math.max(0, dy) });
  };
  const onPointerEnd = (event: React.PointerEvent) => {
    const g = gesture.current;
    if (!g || g.id !== event.pointerId) return;
    gesture.current = null;
    const moved = drag;
    setDrag(null);
    if (!moved) return;
    if (g.axis === "y" && moved.y > SWIPE_CLOSE_PX) onClose();
    else if (g.axis === "x" && many && Math.abs(moved.x) > window.innerWidth * SWIPE_STEP) {
      step(moved.x < 0 ? 1 : -1);
    }
    // Палец отпустили после свайпа — касание не должно закрыть просмотр.
    const swallow = (click: MouseEvent) => {
      click.preventDefault();
      click.stopPropagation();
    };
    window.addEventListener("click", swallow, { capture: true, once: true });
    window.setTimeout(() => window.removeEventListener("click", swallow, { capture: true }), 0);
  };
  const fade = drag ? Math.max(0.35, 1 - drag.y / 400) : 1;

  return createPortal(
    <div
      ref={panelRef}
      tabIndex={-1}
      inert={!open}
      className={`fixed inset-0 z-[60] touch-none bg-black/90 outline-none backdrop-blur-sm transition-opacity duration-base ease-out starting:opacity-0 ${
        open ? "opacity-100" : "pointer-events-none opacity-0"
      }`}
      style={drag ? { opacity: fade, transition: "none" } : undefined}
      onClick={onClose}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerEnd}
      onPointerCancel={onPointerEnd}
      role="dialog"
      aria-modal="true"
      aria-label="Просмотр фото"
    >
      <button
        type="button"
        onClick={onClose}
        aria-label="Закрыть просмотр"
        className="absolute right-4 top-4 z-10 flex size-10 items-center justify-center rounded-full bg-white/10 text-white transition-colors hover:bg-white/20"
      >
        <Icon name="close" className="text-2xl" />
      </button>

      {many ? (
        <>
          <button
            type="button"
            aria-label="Предыдущее фото"
            onClick={(event) => {
              event.stopPropagation();
              step(-1);
            }}
            className="absolute left-4 top-1/2 z-10 flex size-11 -translate-y-1/2 items-center justify-center rounded-full bg-white/10 text-white transition-colors hover:bg-white/20"
          >
            <Icon name="chevron_left" className="text-2xl" />
          </button>
          <button
            type="button"
            aria-label="Следующее фото"
            onClick={(event) => {
              event.stopPropagation();
              step(1);
            }}
            className="absolute right-4 top-1/2 z-10 flex size-11 -translate-y-1/2 items-center justify-center rounded-full bg-white/10 text-white transition-colors hover:bg-white/20"
          >
            <Icon name="chevron_right" className="text-2xl" />
          </button>
        </>
      ) : null}

      <div className="flex h-full w-full items-center justify-center p-4 sm:p-8">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={images[index]}
          alt=""
          draggable={false}
          onClick={(event) => event.stopPropagation()}
          style={
            drag
              ? { translate: `${drag.x}px ${drag.y}px`, transition: "none" }
              : undefined
          }
          className={`max-h-full max-w-full select-none object-contain transition-[scale,translate] duration-base ease-settle starting:scale-[0.96] ${
            open ? "scale-100" : "scale-[0.96]"
          }`}
        />
      </div>

      {many ? (
        <div className="absolute bottom-4 left-1/2 -translate-x-1/2 rounded-full bg-white/10 px-3 py-1.5 text-sm font-medium text-white">
          {index + 1} / {images.length}
        </div>
      ) : null}
    </div>,
    document.body,
  );
}
