/**
 * Общие классы экрана промокода: карточка, панели выбора, поле, кнопки.
 *
 * Панелей две («Разделы целиком» и «Отдельные товары»), и рамка у них обязана
 * совпадать до пикселя: стоят они рядом.
 */

export const CARD = "rounded-xl border border-neutral-border bg-white px-4 py-[18px] @min-[700px]:p-6";

export const PANE = "flex min-w-0 flex-col rounded-lg border border-neutral-border bg-white";
export const PANE_HEAD = "border-b border-neutral-border px-4 pb-3 pt-3.5";
export const PANE_TITLE = "m-0 text-[15px] font-bold";
export const PANE_HINT = "m-0 mt-0.5 text-sm text-neutral-text-secondary";
export const PANE_LIST = "m-0 list-none overflow-auto py-1 @min-[760px]:max-h-[420px]";

export const FIELD =
  "h-11 rounded-lg border border-neutral-border bg-white px-3 text-[15px] text-neutral-text focus:border-primary focus:shadow-[0_0_0_3px_#d4e7fd] focus:outline-none focus:ring-0";

const PRESS =
  "transition-[scale,background-color,border-color,color,box-shadow] duration-fast ease-settle active:scale-[0.97]";

const BTN = `h-11 cursor-pointer rounded-lg border px-5 font-bold disabled:cursor-not-allowed disabled:opacity-50 ${PRESS}`;
export const BTN_PRIMARY = `${BTN} border-transparent bg-primary-dark text-white pointer-hover:bg-[#094fb5]`;
export const BTN_GHOST = `${BTN} border-neutral-border bg-white text-neutral-text pointer-hover:bg-[#f6f8fa]`;
export const BTN_DANGER = `${BTN} border-transparent bg-[#c62828] text-white`;

/**
 * Сегмент «5%» / «Бессрочно». Разметка: `<label class="relative">`, в нём
 * скрытый переключатель (`SEGMENT_INPUT`) и за ним `<span>` с этим классом.
 * Кольцо фокуса рисует `<span>` через `peer`, а не подпись через `:has()`.
 */
export function segmentClass(on: boolean): string {
  return `inline-flex h-11 min-w-16 cursor-pointer items-center justify-center rounded-lg border px-4 font-bold tabular-nums ${PRESS} peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-primary ${
    on
      ? "border-primary-dark bg-[#f3f8ff] text-primary-dark shadow-[inset_0_0_0_1px_var(--color-primary-dark)]"
      : "border-neutral-border bg-white pointer-hover:bg-[#f6f8fa]"
  }`;
}

/** Скрытый переключатель внутри сегмента: остаётся в порядке Tab и у диктора. */
export const SEGMENT_INPUT = "peer absolute m-0 size-px opacity-0";

/** Появление блока, который только что вставили в разметку. */
export const REVEAL =
  "transition-[opacity,translate] duration-base ease-settle starting:-translate-y-1 starting:opacity-0";
