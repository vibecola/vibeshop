"use client";

import { Icon } from "@/components/icons";

/**
 * Круглая кнопка «в начало списка» на телефоне.
 *
 * Одна на товары, ролики, каталог и работы: до этого у товаров она гасла
 * плавно и получала `inert`, а у трёх остальных снималась условием и мигала
 * посреди прокрутки, ровно там, куда человек смотрит. Две реализации одной
 * кнопки — два поведения на соседних экранах.
 *
 * Стоит слева и тише главной кнопки справа: два одинаковых круга по углам
 * спорили бы за внимание. В отступ входит `var(--vv-bottom)`, поправка из
 * `useViewportBottom`, и место панели `--nav-bar-space`: те же, что у самой
 * нижней панели, разойдясь в измерении низа, кнопка и панель разъедутся.
 *
 * `scale-90`, а не `scale-0`: из нуля предмет не появляется, а взрывается.
 * `inert` — потому что погасшая кнопка остаётся в порядке обхода Tab, а
 * нажать «в начало» из ниоткуда бессмысленно.
 */
export function ScrollTopButton({ shown, onClick }: { shown: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label="В начало списка"
      inert={!shown}
      className={`fixed bottom-[calc(var(--nav-bar-space)_+_1rem_+_var(--vv-bottom))] left-4 z-30 flex size-11 items-center justify-center rounded-full border border-gray-200 bg-white text-neutral-text-secondary shadow-lg transition-[opacity,scale] duration-base ease-out md:hidden ${
        shown ? "scale-100 opacity-100" : "pointer-events-none scale-90 opacity-0"
      }`}
    >
      <Icon name="arrow_upward" className="text-[22px]" />
    </button>
  );
}
