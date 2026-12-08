"use client";

import { useEffect, useRef, useState } from "react";

import { Icon } from "@/components/icons";

/**
 * Полоса фильтров над лентой: товары, ролики, каталог специалиста, его работы.
 *
 * Одна полоса на оба состояния. Пока экран не прокручен, это обычный ряд под
 * заголовком. Уехал заголовок, и она же липнет к верху, получает фон и
 * отращивает кнопку возврата к поиску. Раньше эта разметка стояла на четырёх
 * экранах слово в слово, и каждый решал «прилипла ли» своим числом.
 *
 * **Прилипание считает наблюдатель за меткой, а не `scrollTop > 180`.** Число
 * было высотой шапки, записанной второй раз рядом с CSS, и промахивалось в обе
 * стороны. Без баннера шапка товаров на телефоне ниже 180px, и полоса висела
 * прозрачной над плитками. С баннером «покупатели не видят» она выше, и фон
 * появлялся, пока полоса ещё стояла в потоке. Тот же приём, что у `/orders`.
 *
 * Метка стоит прямо перед полосой и забирает её верхний отступ, а `-mb-px`
 * возвращает свой пиксель. Поэтому верх метки и верх полосы совпадают: метка
 * начинает уходить ровно тогда, когда полоса упирается в верх `<main>`.
 * Корень наблюдателя — сам `<main>`: прокручивается он, а не окно.
 *
 * Обе ноды обязаны быть прямыми детьми колонки страницы: `sticky` не выходит
 * за пределы родителя.
 */
export function StickyListBar({
  onSearch,
  onStuckChange,
  children,
}: {
  /** Кнопка в прилипшей полосе: вернуть поле поиска на экран и встать в него. */
  onSearch: () => void;
  /** Тот же сигнал нужен экрану для кнопки «наверх». */
  onStuckChange?: (stuck: boolean) => void;
  children: React.ReactNode;
}) {
  const sentinelRef = useRef<HTMLDivElement>(null);
  const [stuck, setStuck] = useState(false);

  useEffect(() => {
    const sentinel = sentinelRef.current;
    if (!sentinel) return;
    const observer = new IntersectionObserver(
      ([entry]) => setStuck(!entry.isIntersecting),
      { root: sentinel.closest("main"), threshold: 1 },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    onStuckChange?.(stuck);
  }, [stuck, onStuckChange]);

  return (
    <>
      <div ref={sentinelRef} aria-hidden="true" className="-mb-px mt-2.5 h-px md:mt-4" />
      <div
        className={`sticky top-0 z-10 flex items-center gap-2 border-b px-4 py-2 backdrop-blur transition-colors duration-base ease-out md:static md:border-transparent md:bg-transparent md:px-0 md:backdrop-blur-none ${
          stuck
            ? "border-gray-200 bg-background-light/90"
            : "border-transparent bg-background-light/0"
        }`}
      >
        {stuck ? (
          <button
            type="button"
            onClick={onSearch}
            aria-label="К поиску"
            className="flex size-11 shrink-0 items-center justify-center rounded-[10px] bg-[#f0f2f4] text-neutral-text-secondary transition-colors hover:bg-gray-200 md:hidden"
          >
            <Icon name="search" className="text-xl" />
          </button>
        ) : null}
        {children}
      </div>
    </>
  );
}
