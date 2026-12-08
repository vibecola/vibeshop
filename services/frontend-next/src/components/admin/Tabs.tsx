"use client";

import { tablistKeyDown } from "@/components/cabinet/tablist";

/**
 * Полоса вкладок админки.
 *
 * Жила в `app/admin/typesense/_shared/ui.tsx` и переехала сюда, когда вкладки
 * понадобились дашборду: второй такой же полосе пришлось бы заново договориться
 * о высоте, фоне и том, как выглядит выбранная вкладка, а ходят по этим экранам
 * подряд. Настройки Typesense берут её отсюда же.
 *
 * Это переключатель вида, а не ссылки: вкладка меняет то, что показано на месте,
 * и адрес при этом не меняется. Разделу, у которого свой адрес, нужна ссылка, а
 * не вкладка.
 *
 * На телефоне полоса во всю ширину и прокручивается по горизонтали, а вкладки
 * ростом 40px. Раньше она была `inline-flex` без переноса: четыре вкладки
 * модерации видео не помещались в 320px, и последнюю обрезал `<main>` — её
 * просто не было на экране. Обрезать нельзя, переносить в два ряда — плохо
 * (два ряда сегментов читаются как две разные полосы), остаётся прокрутка,
 * как у полосы статусов в товарах. Когда вкладки помещаются, они делят ширину
 * поровну (`flex-1`); когда нет — каждая держит свою ширину и полоса едет.
 */

export type TabOption<T extends string> = { value: T; label: string };

export function Tabs<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
}: {
  value: T;
  options: TabOption<T>[];
  onChange: (value: T) => void;
  ariaLabel: string;
}) {
  return (
    <div
      role="tablist"
      onKeyDown={tablistKeyDown}
      aria-label={ariaLabel}
      className="flex w-full min-w-0 gap-1 overflow-x-auto rounded-lg bg-[#f0f2f4] p-1 text-sm md:inline-flex md:w-auto md:shrink-0"
    >
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(option.value)}
            className={`flex h-10 flex-1 shrink-0 items-center justify-center whitespace-nowrap rounded-md px-3 font-semibold transition-colors md:h-8 md:flex-none ${
              active ? "bg-white text-primary shadow-sm" : "text-gray-600 hover:text-neutral-text"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
