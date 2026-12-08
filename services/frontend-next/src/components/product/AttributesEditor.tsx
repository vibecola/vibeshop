"use client";

import { useRef, useState } from "react";

import { InfoPopover } from "@/components/cabinet/InfoPopover";
import { useHoldDrag } from "@/components/cabinet/useHoldDrag";

/**
 * Характеристики товара — порт блока атрибутов из edit-product.js,
 * перерисованный под телефон по макетам из канвы.
 *
 * Строка это пара «название → значение» плюс отметка «признак различия» (ось
 * вариации). Порядок строк значим: он уезжает на сервер как `sort_order`, и у
 * покупателя характеристики стоят в том же порядке, что и здесь.
 *
 * **Порядок меняется жестом, а не `draggable="true"`.** События HTML5 на
 * телефоне не работают вовсе, то есть порядок там нельзя было поменять никак, и
 * узнать об этом можно было только попробовав. Жест живёт в общем
 * `useHoldDrag`: удержание четверть секунды, отмена при сдвиге, автопрокрутка у
 * краёв. Здесь остаётся только арифметика списка.
 *
 * **Мышь тянет строку только за ручку, а палец — за всю строку.** Расхождение с
 * плитками фотографий намеренное: в строке стоят два поля ввода, и захват всей
 * строки мышью отнял бы у них выделение текста. Пальцу это не мешает — там
 * захват отделён от касания удержанием, а не местом нажатия.
 *
 * **Шаг переноса меряется, а не записан числом.** Место назначения считается
 * делением сдвига на расстояние между строками: строки одинаковые, и замер
 * каждой означал бы ту же высоту, записанную второй раз рядом с CSS.
 *
 * **С клавиатуры — Alt + ↑/↓** на строке в фокусе. Порядок характеристик видит
 * покупатель, значит менять его должно быть можно и без мыши.
 *
 * Подсветка «Заполните для вариации» здесь вычисляемая, а не приклеенная к узлу
 * при вставке, как в оригинале: строка помечена, пока её имя числится осью
 * группы, а значение пустое. В ванильной версии подсветку снимал обработчик
 * ввода — и она не возвращалась, если значение снова стирали.
 */

export type AttributeRow = {
  /** Стабильный ключ строки: имена меняются прямо во время ввода. */
  key: string;
  name: string;
  value: string;
};

let rowCounter = 0;
export function newAttributeRow(name = "", value = ""): AttributeRow {
  return { key: `attr-${++rowCounter}`, name, value };
}

// Сборка тела запроса живёт в `lib/product-attributes.ts`: там её проверяют
// тесты без сборки. Отсюда реэкспорт — ProductEditor берёт её рядом с редактором.
export { collectAttributes } from "@/lib/product-attributes";

/** Запасной шаг: строк меньше двух — мерить нечего, но и переставлять нечего. */
const FALLBACK_STEP = 60;

type Props = {
  rows: AttributeRow[];
  onChange: (rows: AttributeRow[]) => void;
  /** Имена характеристик, отмеченных как признаки различия. */
  axisNames: Set<string>;
  onToggleAxis: (name: string) => void;
  /** Тоглы осей показываются только там, где вариации вообще возможны. */
  showAxisToggles: boolean;
  /** Оси группы: их значения обязательны для публикации варианта. */
  requiredAxisNames: Set<string>;
  showAxisHint: boolean;
};

export function AttributesEditor({
  rows,
  onChange,
  axisNames,
  onToggleAxis,
  showAxisToggles,
  requiredAxisNames,
  showAxisHint,
}: Props) {
  const rowRefs = useRef<(HTMLDivElement | null)[]>([]);
  const stepRef = useRef(FALLBACK_STEP);
  /** Куда встанет поднятая строка и на сколько она уехала от своего места. */
  const [drop, setDrop] = useState<{ to: number; dy: number }>({ to: -1, dy: 0 });

  function move(from: number, to: number) {
    if (from === to || to < 0 || to >= rows.length) return;
    const next = [...rows];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    onChange(next);
  }

  const { dragIndex, begin } = useHoldDrag({
    onLift: () => {
      // Шаг — расстояние между соседними строками: высота плюс зазор.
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
      const to = Math.min(rows.length - 1, Math.max(0, from + Math.round(delta.y / step)));
      // Автопрокрутка держит кадры, пока палец стоит на месте: новый объект на
      // каждый кадр перерисовывал бы список впустую.
      setDrop((prev) => (prev.to === to && prev.dy === delta.y ? prev : { to, dy: delta.y }));
    },
    onDrop: (from) => {
      if (drop.to >= 0) move(from, drop.to);
      setDrop({ to: -1, dy: 0 });
    },
    onCancel: () => setDrop({ to: -1, dy: 0 }),
  });

  const dragging = dragIndex >= 0;

  function patchRow(index: number, patch: Partial<AttributeRow>) {
    onChange(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));
  }

  function removeRow(index: number) {
    const removed = rows[index];
    onChange(rows.filter((_, i) => i !== index));
    // Снятая характеристика перестаёт быть осью: держать в осях имя, которого
    // в товаре больше нет, значит отправить на сервер ось без значения.
    const name = removed.name.trim();
    if (name && axisNames.has(name)) onToggleAxis(name);
  }

  function onRowKeyDown(event: React.KeyboardEvent, index: number) {
    if (!event.altKey) return;
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    move(index, index + (event.key === "ArrowUp" ? -1 : 1));
  }

  const addRow = () => onChange([...rows, newAttributeRow()]);

  return (
    <section className="rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-sm md:p-6 dark:border-gray-700 dark:bg-[#1a2632]">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-baseline gap-2">
            <h3 className="text-base font-bold text-neutral-text dark:text-white">
              Характеристики товара
            </h3>
            {rows.length ? (
              <span className="text-xs text-[#9ca3af]">{rows.length}</span>
            ) : null}
          </div>
          <p className="mt-1 text-xs leading-relaxed text-[#6b7280]">
            Размер, вес, материал, ГОСТ. По ним покупатели фильтруют каталог.
            Удерживайте строку или тяните за ручку, чтобы поменять порядок: у
            покупателя они стоят в том же порядке, что и здесь.
          </p>
          {showAxisHint ? (
            <p className="mt-1.5 flex flex-wrap items-center gap-1 text-xs text-primary/70">
              <span className="material-symbols-outlined text-[13px]">info</span>
              Нажмите
              <span className="inline-flex size-4 items-center justify-center rounded bg-primary/15 text-primary">
                <span className="material-symbols-outlined text-[11px]">tune</span>
              </span>
              чтобы отметить признак различия между вариантами (например, Цвет
              или Размер)
            </p>
          ) : null}
        </div>
        <button
          type="button"
          onClick={addRow}
          className="flex h-8 shrink-0 items-center gap-1 rounded-lg bg-primary/10 px-3 text-xs font-bold text-primary transition-colors hover:bg-primary/20"
        >
          <span className="material-symbols-outlined text-base">add</span> Добавить
        </button>
      </div>

      {/* `touch-action` включается только после подъёма: поставленный заранее,
          он убил бы прокрутку списка целиком. */}
      <div
        className="relative mt-4 space-y-2"
        style={dragging ? { touchAction: "none", userSelect: "none" } : undefined}
      >
        {rows.map((row, index) => {
          const name = row.name.trim();
          const isAxis = !!name && axisNames.has(name);
          const needsValue =
            !!name && requiredAxisNames.has(name) && row.value.trim() === "";
          const lifted = dragIndex === index;

          let shift = 0;
          if (dragging && !lifted && drop.to >= 0) {
            if (dragIndex < drop.to && index > dragIndex && index <= drop.to) shift = -1;
            if (dragIndex > drop.to && index < dragIndex && index >= drop.to) shift = 1;
          }

          return (
            <div
              key={row.key}
              ref={(node) => {
                rowRefs.current[index] = node;
              }}
              onKeyDown={(event) => onRowKeyDown(event, index)}
              onPointerDown={(event) => {
                const fromHandle = !!(event.target as HTMLElement | null)?.closest?.(
                  "[data-drag-handle]",
                );
                // Мышью — только за ручку: захват всей строки отнял бы у полей
                // выделение текста. Пальцем — за всю строку, там захват отделён
                // от касания удержанием, а не местом нажатия.
                if (event.pointerType === "mouse" && !fromHandle) return;
                begin(event, index, fromHandle);
              }}
              style={
                lifted
                  ? { transform: `translateY(${drop.dy}px) scale(1.03)`, zIndex: 20 }
                  : {
                      transform: `translateY(${shift * stepRef.current}px)`,
                      transition: "transform var(--duration-base) var(--ease-settle)",
                    }
              }
              className={`relative flex items-center gap-1 rounded-lg border bg-white pr-1 md:gap-1.5 md:pr-2 dark:bg-gray-800/30 ${
                needsValue
                  ? "border-2 border-amber-500 bg-amber-500/[0.06]"
                  : lifted
                    ? "border-primary shadow-[0_12px_28px_rgba(17,20,24,.2)]"
                    : "border-[#e5e7eb] dark:border-gray-700"
              }`}
            >
              {isAxis ? (
                <span
                  aria-hidden="true"
                  className="absolute inset-y-2 left-0 w-0.5 rounded-full bg-primary"
                />
              ) : null}

              <button
                type="button"
                data-drag-handle=""
                aria-label="Переставить характеристику: тяните или Alt со стрелками"
                title="Тяните, чтобы переставить. С клавиатуры — Alt + ↑/↓"
                className={`flex h-11 w-7 shrink-0 cursor-grab touch-none items-center justify-center transition-colors active:cursor-grabbing ${
                  lifted ? "text-primary" : "text-gray-300 dark:text-gray-600"
                }`}
              >
                {/* Значка «шесть точек» в наборе Material Symbols нет, поэтому
                    контур нарисован здесь, а не взят по имени. */}
                <svg
                  viewBox="0 0 24 24"
                  width="17"
                  height="17"
                  fill="currentColor"
                  aria-hidden="true"
                >
                  <circle cx="9" cy="6" r="1.7" />
                  <circle cx="15" cy="6" r="1.7" />
                  <circle cx="9" cy="12" r="1.7" />
                  <circle cx="15" cy="12" r="1.7" />
                  <circle cx="9" cy="18" r="1.7" />
                  <circle cx="15" cy="18" r="1.7" />
                </svg>
              </button>

              {showAxisToggles ? (
                <button
                  type="button"
                  title={
                    isAxis
                      ? "Признак различия (нажмите чтобы убрать)"
                      : "Отметить как признак различия"
                  }
                  aria-pressed={isAxis}
                  onClick={() => {
                    if (name) onToggleAxis(name);
                  }}
                  className={`flex size-7 shrink-0 items-center justify-center rounded-md transition-all ${
                    isAxis
                      ? "bg-primary/15 text-primary"
                      : "text-gray-300 hover:bg-gray-100 hover:text-gray-400 dark:text-gray-600 dark:hover:bg-gray-800"
                  }`}
                >
                  <span className="material-symbols-outlined text-[15px]">tune</span>
                </button>
              ) : null}

              <input
                type="text"
                value={row.name}
                placeholder="Характеристика"
                aria-label="Название характеристики"
                onChange={(event) => patchRow(index, { name: event.target.value })}
                className="min-w-0 flex-1 rounded-lg border-0 bg-transparent px-1.5 py-2.5 text-sm font-bold text-neutral-text outline-none placeholder:font-normal placeholder:text-[#9ca3af] md:border md:border-[#d1d5db] md:bg-white md:px-3 md:py-2 md:focus:border-primary md:focus:ring-1 md:focus:ring-primary dark:text-white md:dark:border-gray-600 md:dark:bg-gray-800"
              />

              <span aria-hidden="true" className="h-5 w-px shrink-0 bg-[#e5e7eb] md:hidden" />

              <input
                type="text"
                value={row.value}
                placeholder="Значение"
                aria-label="Значение характеристики"
                onChange={(event) => patchRow(index, { value: event.target.value })}
                className="min-w-0 flex-1 rounded-lg border-0 bg-transparent px-1.5 py-2.5 text-sm text-neutral-text outline-none placeholder:text-[#9ca3af] md:border md:border-[#d1d5db] md:bg-white md:px-3 md:py-2 md:focus:border-primary md:focus:ring-1 md:focus:ring-primary dark:text-white md:dark:border-gray-600 md:dark:bg-gray-800"
              />

              {needsValue ? (
                <span className="hidden shrink-0 self-center rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold whitespace-nowrap text-amber-600 lg:inline dark:bg-amber-900/30 dark:text-amber-400">
                  Заполните для вариации
                </span>
              ) : null}

              <button
                type="button"
                title="Удалить"
                aria-label="Удалить характеристику"
                onClick={() => removeRow(index)}
                className="flex size-8 shrink-0 items-center justify-center rounded-lg text-[#cbd5e1] transition-colors hover:bg-red-50 hover:text-red-500 dark:text-gray-600 dark:hover:bg-red-900/30"
              >
                <span className="material-symbols-outlined text-lg">close</span>
              </button>
            </div>
          );
        })}
      </div>

      {/* Большая кнопка в конце списка — для телефона: до кнопки в шапке после
          семи строк надо возвращаться прокруткой. На широком экране шапка
          рядом, и вторая кнопка была бы вторым способом сделать одно и то же. */}
      <button
        type="button"
        onClick={addRow}
        className="mt-2 flex h-11 w-full items-center justify-center gap-1.5 rounded-lg border-[1.5px] border-dashed border-[#cbd5e1] bg-[#fbfcfd] text-[13px] font-bold text-[#6b7280] transition-colors hover:border-primary hover:text-primary md:hidden dark:border-gray-600 dark:bg-gray-800/30"
      >
        <span className="material-symbols-outlined text-base">add</span>
        Ещё характеристика
      </button>

      {rows.length === 0 ? (
        <p className="mt-3 text-center text-sm text-[#9ca3af] md:mt-4">
          Характеристик пока нет
        </p>
      ) : null}

      {showAxisToggles ? (
        <div className="mt-3 flex items-center gap-2 border-t border-[#f1f5f9] pt-3 dark:border-gray-700">
          <span
            aria-hidden="true"
            className="inline-block h-[15px] w-0.5 rounded-full bg-primary"
          />
          <span className="text-[11px] text-[#6b7280] md:text-xs">
            Синяя полоса — по этому признаку различаются варианты товара
          </span>
        </div>
      ) : null}
    </section>
  );
}

/** Подсказка «что такое признак различия» — та же, что в шапке блока вариантов. */
export function AxisInfoPopover() {
  return (
    <InfoPopover label="Что такое признак различия?" width={260} small>
      <span className="block">
        По каким характеристикам ваши варианты отличаются друг от друга?
      </span>
      <span className="info-example block">
        Цвет, размер, объём, длина, диаметр, фасовка
      </span>
    </InfoPopover>
  );
}
