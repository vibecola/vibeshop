"use client";

import { useEffect, useRef, useState } from "react";

import { Icon } from "@/components/icons";
import type { City } from "@/lib/cities";

import { FIELD } from "./sections";

/**
 * Выбор городов: строка поиска, подсказки под ней и чипы выбранного.
 *
 * Виджет один на две формы — географию компании и географию работы
 * специалиста. Вопрос у них дословно один («в каких городах вы работаете»), а
 * различается обрамление: у компании лимит, отметка «в городе есть точки
 * продаж» и запрет убирать такой город, у специалиста ни того, ни другого.
 * Обрамление и осталось в секциях, сюда переехал сам выбор — иначе на экране
 * появилась бы вторая строка поиска со своим порогом подсказок и своей
 * высотой чипа, и они разошлись бы на первой правке.
 *
 * Чип высотой 44 и крестик 36 внутри него: на 320px чип в 30 пикселей с
 * крестиком в 14 промахивался мимо обоих — и мимо города, и мимо крестика.
 */

type Props = {
  /** Выбранные города. */
  cities: City[];
  /** Справочник, из которого выбирают. */
  allCities: City[];
  onAdd: (city: City) => void;
  onRemove: (cityId: number) => void;
  /** Выбор выключен целиком: у компании это «работаем по всей России». */
  disabled?: boolean;
  /** Предел, после которого подсказки говорят «больше нельзя». */
  limit?: number;
  placeholder?: string;
  /** Что написать, когда не выбрано ничего. */
  emptyText: string;
  /** Значок внутри чипа: у компании — «в городе есть точки продаж». */
  badge?: (city: City) => React.ReactNode;
};

export function CityPicker({
  cities,
  allCities,
  onAdd,
  onRemove,
  disabled = false,
  limit,
  placeholder = "Добавить город",
  emptyText,
  badge,
}: Props) {
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  // Клик мимо закрывает подсказки — тот же обработчик на документе, что был в
  // оригинале, только со снятием при размонтировании.
  useEffect(() => {
    function onDocumentClick(event: MouseEvent) {
      if (!containerRef.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("click", onDocumentClick);
    return () => document.removeEventListener("click", onDocumentClick);
  }, []);

  const query = search.toLowerCase().trim();
  const matches = query
    ? allCities
        .filter(
          (city) =>
            city.name.toLowerCase().includes(query) &&
            !cities.some((selected) => selected.id === city.id),
        )
        .slice(0, 10)
    : [];
  const limitReached = limit !== undefined && cities.length >= limit;

  function pick(city: City) {
    onAdd(city);
    setSearch("");
    setOpen(false);
  }

  return (
    <div className={`flex flex-col gap-3 ${disabled ? "pointer-events-none opacity-50" : ""}`}>
      <div ref={containerRef} className="relative w-full md:max-w-md">
        <Icon
          name="search"
          className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[19px] text-gray-400"
        />
        <input
          type="text"
          value={search}
          autoComplete="off"
          placeholder={placeholder}
          aria-label={placeholder}
          disabled={disabled}
          onChange={(event) => {
            setSearch(event.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          className={`${FIELD} pl-10 pr-4`}
        />
        {open && query ? (
          <div className="absolute z-20 mt-1 max-h-56 w-full overflow-y-auto rounded-xl border border-gray-200 bg-white shadow-lg">
            {limitReached ? (
              <div className="px-4 py-3 text-sm text-gray-500">Достигнут лимит городов</div>
            ) : matches.length === 0 ? (
              <div className="px-4 py-3 text-sm text-gray-500">Город не найден</div>
            ) : (
              matches.map((city) => (
                <button
                  key={city.id}
                  type="button"
                  onClick={() => pick(city)}
                  className="flex min-h-[46px] w-full items-center gap-2 border-b border-gray-50 px-4 text-left text-[15px] text-gray-700 transition-colors last:border-0 md:min-h-0 md:py-2.5 md:text-sm md:hover:bg-gray-100"
                >
                  <Icon name="location_on" className="text-base text-gray-400" />
                  {city.name}
                </button>
              ))
            )}
          </div>
        ) : null}
      </div>

      {cities.length ? (
        <div className="flex flex-wrap gap-2">
          {cities.map((city) => (
            <span
              key={city.id}
              className="inline-flex h-11 items-center gap-1 rounded-xl border border-primary/20 bg-primary/[0.09] pl-3 pr-1 text-sm font-bold text-primary"
            >
              {city.name}
              {badge?.(city)}
              <button
                type="button"
                aria-label={`Убрать город ${city.name}`}
                onClick={() => onRemove(city.id)}
                className="flex size-9 items-center justify-center rounded-[9px] transition-colors md:hover:bg-red-100 md:hover:text-red-500"
              >
                <Icon name="close" className="text-[17px]" />
              </button>
            </span>
          ))}
        </div>
      ) : (
        <p className="text-sm leading-snug text-neutral-text-secondary">{emptyText}</p>
      )}
    </div>
  );
}
