"use client";

import { useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import type { SortOption } from "@/lib/analytics";

import { PillGroup } from "./SegmentedControl";

/**
 * Выбор сортировки: таблетки на широком экране, шторка на телефоне.
 *
 * Ряд из шести таблеток в 390 точек переносится в три строки и съедает первый
 * экран, ради которого сюда и зашли. Но дело не только в месте: сортировка
 * здесь перестала быть настройкой порядка и стала вопросом — «чаще
 * показывают» это про показы, и они же стоят в строке крупно. У такого выбора
 * есть объяснение на каждый пункт (`hint`), и читать его надо там, где выбор
 * делают. В таблетку объяснение не влезает вовсе, а под ней видно только
 * объяснение уже выбранного.
 *
 * Один компонент на оба экрана, а не два вызова на местах: значение,
 * обработчик и список у них общие, и разъехавшись, широкий экран и телефон
 * предлагали бы разные наборы сортировок.
 */
export function SortControl<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
}: {
  options: readonly SortOption<T>[];
  value: T;
  onChange: (value: T) => void;
  ariaLabel: string;
}) {
  const [open, setOpen] = useState(false);
  const active = options.find((option) => option.value === value) ?? options[0];

  return (
    <>
      <div className="hidden md:block">
        <PillGroup
          ariaLabel={ariaLabel}
          options={options}
          value={value}
          onChange={onChange}
        />
      </div>

      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
        aria-label={ariaLabel}
        className="flex h-11 w-full items-center gap-2 rounded-[10px] border-[1.5px] border-neutral-border bg-white px-3 text-left text-[13.5px] font-bold text-neutral-text transition-transform duration-fast ease-settle active:scale-[0.98] md:hidden"
      >
        <Icon
          name="arrow_downward"
          className="shrink-0 text-[18px] text-neutral-text-secondary"
        />
        <span className="flex-1 truncate">{active?.label}</span>
        <Icon
          name="keyboard_arrow_down"
          className="shrink-0 text-[18px] text-neutral-text-secondary"
        />
      </button>

      <BottomSheet
        open={open}
        onClose={() => setOpen(false)}
        title="Сортировка"
      >
        <div className="-mx-4 -my-4">
          {options.map((option) => {
            const on = option.value === value;
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={on}
                onClick={() => {
                  onChange(option.value);
                  setOpen(false);
                }}
                className={`flex w-full items-start gap-2.5 px-4 py-3 text-left ${
                  on ? "bg-[#f2f8fe]" : "bg-white"
                }`}
              >
                {/* Галочка занимает место всегда: спрятанная целиком, она
                    сдвигала бы подписи невыбранных пунктов влево, и список
                    дёргался бы на каждом выборе. */}
                <Icon
                  name="check"
                  className={`mt-0.5 shrink-0 text-[18px] text-primary ${
                    on ? "" : "invisible"
                  }`}
                />
                <span className="min-w-0">
                  <span
                    className={`block text-[14.5px] font-bold leading-tight ${
                      on ? "text-primary" : "text-neutral-text"
                    }`}
                  >
                    {option.label}
                  </span>
                  <span className="mt-0.5 block text-[11.5px] leading-snug text-neutral-text-secondary">
                    {option.hint}
                  </span>
                </span>
              </button>
            );
          })}
        </div>
      </BottomSheet>
    </>
  );
}
