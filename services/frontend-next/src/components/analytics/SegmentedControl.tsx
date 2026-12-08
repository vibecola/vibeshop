"use client";

/**
 * Переключатель-сегменты. В Jinja-версии таких было три штуки, и каждый
 * подсвечивался своей функцией markActive поверх classList — здесь это один
 * компонент, потому что разница между ними только в списке значений.
 */

type Props<T extends string | number> = {
  options: readonly { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
  ariaLabel: string;
  /** Крупный — период страницы, мелкий — метрика внутри карточки. */
  size?: "md" | "sm";
  /**
   * Растянуть на всю ширину — но только на телефоне.
   *
   * Там переключатель стоит один в строке, и прижатый влево он оставляет
   * справа пустоту, в которой глаз ищет ещё одну кнопку. На широком экране он
   * соседствует с заголовком и кнопкой «Все …», и растянутый растолкал бы их.
   */
  stretch?: boolean;
};

/**
 * На телефоне полоса не переносится, а прокручивается, и кнопки в ней не
 * ниже 40px.
 *
 * Перенос (`flex-wrap`) остаётся широкому экрану: там семь пилюль сортировки
 * в шапке карточки ложатся в два ровных ряда. На телефоне тот же перенос
 * давал рваную лесенку — «Архитектура / Интерьеры» в первом ряду, «Все» одна
 * во втором, — и глаз читал её как две разные полосы. Прокрутка держит полосу
 * одной, а с `stretch` кнопки делят ширину, пока помещаются, и начинают ехать,
 * когда перестают: ничего не обрезается.
 *
 * Мелкий размер (`sm`) на телефоне ростом с обычный: 30px под пальцем — это
 * промах через раз, и разница «крупный/мелкий» там остаётся в шрифте.
 */
export function SegmentedControl<T extends string | number>({
  options,
  value,
  onChange,
  ariaLabel,
  size = "md",
  stretch = false,
}: Props<T>) {
  const padding =
    size === "md"
      ? "min-h-10 px-4 py-2 text-sm md:min-h-0"
      : "min-h-10 px-3 py-1.5 text-[13px] md:min-h-0";

  return (
    <div
      role="group"
      aria-label={ariaLabel}
      className={`flex shrink-0 items-center gap-1 overflow-x-auto rounded-lg bg-[#f0f2f4] p-1 md:flex-wrap md:overflow-visible ${
        stretch ? "w-full md:w-auto" : "max-w-full"
      }`}
    >
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={String(option.value)}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(option.value)}
            className={`shrink-0 whitespace-nowrap rounded-md font-bold transition-all ${padding} ${
              stretch ? "flex-1 md:flex-none" : ""
            } ${
              active
                ? "bg-white text-primary shadow-xs"
                : "text-neutral-text-secondary hover:text-neutral-text"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

/**
 * Кнопки-«таблетки» сортировки. Отдельно от сегментов намеренно: у сортировки
 * подписи длинные, в общий серый жёлоб они не помещаются и переносятся хуже.
 */
export function PillGroup<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
}: {
  options: readonly { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
  ariaLabel: string;
}) {
  return (
    <div role="group" aria-label={ariaLabel} className="flex flex-wrap gap-2">
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(option.value)}
            className={`rounded-full border-[1.5px] px-3.5 py-2 text-[13px] font-bold transition-colors ${
              active
                ? "border-primary bg-primary text-white"
                : "border-neutral-border bg-white text-neutral-text-secondary hover:border-primary/40 hover:text-neutral-text"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
