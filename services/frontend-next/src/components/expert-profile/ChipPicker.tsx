"use client";

import { useState } from "react";

import { FIELD } from "@/components/cabinet/sections";
import { Icon } from "@/components/icons";

/**
 * Выбор из справочника чипами: специализации и ценовые сегменты.
 *
 * В оригинале это были два разных виджета: профессии — чипы с фильтром,
 * сегменты — свой выпадающий список с поиском, галочками и обработчиками
 * `Escape` и клика мимо. Вопрос у них один («отметьте подходящее из готового
 * списка»), списки короткие, и второй виджет стоил трёхсот строк ради того же
 * ответа. Здесь один: варианты видно сразу, отметка — нажатие.
 *
 * Строка поиска появляется, только когда вариантов действительно много
 * (`searchAfter`): у сегментов их четыре, и поле фильтра над четырьмя чипами
 * — это лишняя клавиатура, вылезающая на пол-экрана телефона.
 *
 * Чип высотой 44: это нижняя граница уверенного попадания пальцем, и она же
 * отделяет чипы друг от друга на 320px, где в строку их влезает два.
 */

type Option = { id: number; name: string };

type Props = {
  options: Option[];
  selected: number[];
  onChange: (ids: number[]) => void;
  /** Сколько можно отметить. Не задано — сколько угодно. */
  max?: number;
  /** Начиная со скольких вариантов показывать фильтр. */
  searchAfter?: number;
  searchPlaceholder?: string;
  /** Что написать, когда справочник пуст: списка нет, а не выбор пуст. */
  emptyText: string;
};

export function ChipPicker({
  options,
  selected,
  onChange,
  max,
  searchAfter = 12,
  searchPlaceholder = "Найти в списке",
  emptyText,
}: Props) {
  const [search, setSearch] = useState("");

  if (!options.length) {
    return <p className="text-sm leading-snug text-neutral-text-secondary">{emptyText}</p>;
  }

  const query = search.trim().toLowerCase();
  const visible = query
    ? options.filter((option) => option.name.toLowerCase().includes(query))
    : options;
  const atLimit = max !== undefined && selected.length >= max;

  function toggle(id: number) {
    if (selected.includes(id)) {
      onChange(selected.filter((item) => item !== id));
      return;
    }
    if (atLimit) return;
    onChange([...selected, id]);
  }

  return (
    <div className="flex flex-col gap-2.5">
      {options.length > searchAfter ? (
        <div className="relative">
          <Icon
            name="search"
            className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[19px] text-gray-400"
          />
          <input
            type="text"
            value={search}
            autoComplete="off"
            placeholder={searchPlaceholder}
            aria-label={searchPlaceholder}
            onChange={(event) => setSearch(event.target.value)}
            className={`${FIELD} pl-10 pr-4`}
          />
        </div>
      ) : null}

      {visible.length === 0 ? (
        <p className="py-1 text-sm text-gray-400">Ничего не найдено</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          {visible.map((option) => {
            const active = selected.includes(option.id);
            const blocked = atLimit && !active;
            return (
              <button
                key={option.id}
                type="button"
                aria-pressed={active}
                disabled={blocked}
                onClick={() => toggle(option.id)}
                // Отклик приходит на касании, а не на отпускании: сжатие в
                // 150 мс подтверждает нажатие раньше, чем перерисуется список.
                className={`flex min-h-11 items-center gap-1.5 rounded-xl border px-3.5 text-[15px] font-bold transition-[scale,background-color,border-color] duration-fast ease-out active:scale-[0.97] md:min-h-10 md:text-sm ${
                  active
                    ? "border-primary bg-primary text-white"
                    : blocked
                      ? "cursor-not-allowed border-transparent bg-[#f0f2f4] text-gray-400 opacity-60"
                      : "border-transparent bg-[#f0f2f4] text-gray-700 md:hover:bg-gray-200"
                }`}
              >
                {active ? <Icon name="check" className="text-base" /> : null}
                {option.name}
              </button>
            );
          })}
        </div>
      )}

      {atLimit ? (
        <p className="flex items-start gap-1.5 text-xs leading-snug text-amber-600">
          <Icon name="info" className="mt-px shrink-0 text-sm" />
          Больше выбрать нельзя. Снимите отметку, чтобы поставить другую.
        </p>
      ) : null}
    </div>
  );
}
