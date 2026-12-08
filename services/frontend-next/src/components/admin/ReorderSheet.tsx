"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { useHoldDrag } from "@/components/cabinet/useHoldDrag";

/**
 * Шторка «поменять порядок»: сегменты специалистов и комнаты.
 *
 * Порядок в обоих справочниках хранится одинаково (`sort_order` у записи) и
 * сохраняется одинаково (`[{id, sort_order}]` одним запросом), поэтому список,
 * жест и клавиатура здесь одни. Различаются только подписи и адрес ручки, и они
 * приезжают пропами.
 *
 * **Порядок меняют здесь и только здесь.** У комнат в оригинале было два места
 * сразу: числовое поле «Порядок» в форме правки и отдельное окно с
 * перетаскиванием. Два способа сказать одно и то же расходятся на первом же
 * переносе: список показывает новый порядок, поле в форме — старое число.
 * Поэтому числового поля в форме комнаты больше нет.
 *
 * **Порядок меняется на полном списке, а не на найденном.** В оригинале
 * сегментов перенос отключался, пока в поиске что-то набрано, и подсказка
 * просила сбросить поиск: «выше» и «ниже» посреди отфильтрованного списка
 * означали бы не то, что видно. Здесь список свой и всегда полный.
 *
 * Жест — общий `useHoldDrag`: удержание четверть секунды, отмена при сдвиге,
 * автопрокрутка у краёв. `draggable="true"` из оригиналов на телефоне не
 * работает вовсе, то есть порядок там нельзя было поменять ни одним пальцем.
 * С клавиатуры перенос делают Alt со стрелками, как у характеристик товара.
 */

export type ReorderItem = {
  id: number;
  name: string;
  /** Снимок слева от названия: у комнат он и отличает их друг от друга. */
  imageUrl?: string | null;
  /** Значок вместо снимка, когда снимка нет. */
  icon: string;
};

type Props = {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  /** Записи в текущем порядке. */
  items: ReorderItem[];
  /** Сохранить: приезжают id в новом порядке, позиция в массиве и есть порядок. */
  onSave: (orderedIds: number[]) => Promise<void>;
};

/** Запас на случай, когда высоту строки ещё не измерили: список пуст в кадре. */
const FALLBACK_STEP = 56;

export function ReorderSheet({ open, onClose, title, subtitle, items, onSave }: Props) {
  const [order, setOrder] = useState<ReorderItem[]>(items);
  const [saving, setSaving] = useState(false);
  const rowRefs = useRef<(HTMLLIElement | null)[]>([]);
  const stepRef = useRef(FALLBACK_STEP);
  const [drop, setDrop] = useState<{ to: number; dy: number }>({ to: -1, dy: 0 });

  // Открытие начинает список заново: пока шторка была закрыта, запись могли
  // переименовать, добавить или удалить, и показывать снимок прошлого открытия
  // значило бы предложить сохранить порядок, которого уже нет.
  useEffect(() => {
    if (open) setOrder(items);
  }, [open, items]);

  function move(from: number, to: number) {
    if (from === to || to < 0 || to >= order.length) return;
    const next = [...order];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    setOrder(next);
  }

  const { dragIndex, begin } = useHoldDrag({
    onLift: () => {
      const first = rowRefs.current[0];
      const second = rowRefs.current[1];
      stepRef.current =
        first && second
          ? Math.abs(second.offsetTop - first.offsetTop) || FALLBACK_STEP
          : (first?.offsetHeight ?? FALLBACK_STEP);
      setDrop({ to: -1, dy: 0 });
    },
    onMove: (from, delta) => {
      const step = stepRef.current || FALLBACK_STEP;
      const to = Math.min(order.length - 1, Math.max(0, from + Math.round(delta.y / step)));
      setDrop((prev) => (prev.to === to && prev.dy === delta.y ? prev : { to, dy: delta.y }));
    },
    onDrop: (from) => {
      if (drop.to >= 0) move(from, drop.to);
      setDrop({ to: -1, dy: 0 });
    },
    onCancel: () => setDrop({ to: -1, dy: 0 }),
  });

  const dragging = dragIndex >= 0;
  const changed = order.some((item, index) => item.id !== items[index]?.id);

  async function save() {
    if (!changed) {
      onClose();
      return;
    }
    setSaving(true);
    try {
      await onSave(order.map((item) => item.id));
    } finally {
      setSaving(false);
    }
  }

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      dismissible={!saving}
      title={title}
      subtitle={subtitle}
      footer={
        // Подпись состояния на телефоне стоит своей строкой над кнопками:
        // вместе с «Отмена» и «Сохранить порядок» в одну строку это 350px, и
        // главная кнопка уезжала за край на 320.
        <div className="flex flex-wrap items-center gap-2.5">
          <p className="w-full text-xs text-neutral-text-secondary sm:mr-auto sm:w-auto">
            {changed ? "Порядок изменён" : "Порядок прежний"}
          </p>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="h-12 shrink-0 rounded-lg border border-[#d1d5db] bg-white px-4 text-[15px] font-bold text-gray-700 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={() => void save()}
            disabled={saving}
            className="h-12 flex-1 rounded-lg bg-primary px-5 text-[15px] font-bold text-white transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-60 sm:flex-none"
          >
            {saving ? "Сохраняем…" : "Сохранить порядок"}
          </button>
        </div>
      }
    >
      <p className="mb-3 text-xs leading-relaxed text-neutral-text-secondary">
        Удерживайте строку и ведите на новое место. С клавиатуры: Alt со
        стрелками вверх и вниз.
      </p>

      {/* `touch-action` включается только после подъёма: поставленный заранее,
          он отнял бы у списка прокрутку целиком. */}
      <ul
        className="relative flex flex-col gap-2"
        style={dragging ? { touchAction: "none", userSelect: "none" } : undefined}
      >
        {order.map((item, index) => {
          const lifted = dragIndex === index;
          let shift = 0;
          if (dragging && !lifted && drop.to >= 0) {
            if (dragIndex < drop.to && index > dragIndex && index <= drop.to) shift = -1;
            if (dragIndex > drop.to && index < dragIndex && index >= drop.to) shift = 1;
          }

          return (
            <li
              key={item.id}
              ref={(node) => {
                rowRefs.current[index] = node;
              }}
              tabIndex={0}
              aria-label={`${item.name}: позиция ${index + 1} из ${order.length}`}
              onKeyDown={(event) => {
                if (!event.altKey) return;
                if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
                event.preventDefault();
                move(index, index + (event.key === "ArrowUp" ? -1 : 1));
              }}
              onPointerDown={(event) => {
                const fromHandle = !!(event.target as HTMLElement | null)?.closest?.(
                  "[data-drag-handle]",
                );
                // Мышью — только за ручку. Пальцем — за всю строку: там захват
                // отделён от касания удержанием, а не местом нажатия.
                if (event.pointerType === "mouse" && !fromHandle) return;
                begin(event, index, fromHandle);
              }}
              style={
                lifted
                  ? { transform: `translateY(${drop.dy}px) scale(1.02)`, zIndex: 20 }
                  : {
                      transform: `translateY(${shift * stepRef.current}px)`,
                      transition: "transform var(--duration-base) var(--ease-settle)",
                    }
              }
              className={`relative flex items-center gap-3 rounded-lg border bg-white px-2 py-2 ${
                lifted
                  ? "border-primary shadow-[0_12px_28px_rgba(17,20,24,.2)]"
                  : "border-neutral-border"
              }`}
            >
              <span
                data-drag-handle=""
                aria-hidden="true"
                className="flex size-8 shrink-0 cursor-grab items-center justify-center rounded-lg text-neutral-text-secondary"
                style={{ touchAction: "none" }}
              >
                <span className="material-symbols-outlined text-[21px]">drag_indicator</span>
              </span>

              <span className="flex size-10 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[#f0f2f4]">
                {item.imageUrl ? (
                  <img src={item.imageUrl} alt="" className="size-full object-cover" />
                ) : (
                  <span className="material-symbols-outlined text-[19px] text-neutral-text-secondary">
                    {item.icon}
                  </span>
                )}
              </span>

              <span className="min-w-0 flex-1 truncate text-sm font-medium text-neutral-text">
                {item.name}
              </span>
              <span className="shrink-0 text-xs tabular-nums text-neutral-text-secondary">
                {index + 1}
              </span>
            </li>
          );
        })}
      </ul>
    </BottomSheet>
  );
}
