"use client";

import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import {
  popoverMotion,
  POPOVER_SURFACE,
  useDismiss,
  usePopoverAlign,
} from "@/components/admin/popover";
import { Icon } from "@/components/icons";

/**
 * Поле-список в форме: «Тип услуги», «Формат цены», «За что».
 *
 * Свой список, а не `<select>`, по той же причине, что `FilterSelect` в
 * админке: системный рисует браузер — серое меню ОС, у которого не настроить
 * ни вид, ни появление, ни вторую строку с пояснением. Окно, движение и
 * клавиатура — те же, что у отборов (`components/admin/popover`), а кнопка
 * выглядит как соседние поля формы, а не как отбор: подпись у поля своя,
 * снаружи, и внутри кнопки только выбранное значение.
 *
 * Клавиатура как у системного: стрелки, Home/End, Enter и пробел выбирают,
 * Escape закрывает и возвращает фокус, буква прыгает к пункту на неё.
 * Окно открывается вверх, если снизу ему не хватает места: «За что» стоит
 * низко, и вниз оно уходило бы под нижнюю полосу с «Сохранить».
 *
 * `searchable` ставит над пунктами строку поиска — для длинных списков вроде
 * городов. Фокус тогда в строке: буквы печатаются в неё, стрелки и Enter
 * по-прежнему ходят по пунктам. Высота окна с поиском постоянная: укоротись
 * оно по мере ввода, оно прыгало бы под пальцем, и человек промахивался.
 */

/** Ключ сравнения для поиска: регистр, ё/е и лишние пробелы не различаются. */
function searchKey(text: string): string {
  return text.toLocaleLowerCase("ru").replaceAll("ё", "е").replace(/\s+/g, " ").trim();
}

export type FormSelectOption<T extends string = string> = {
  value: T;
  title: string;
  /** Вторая строка мелким шрифтом: что сюда относится. */
  hint?: string;
  /** Значок перед названием — и в кнопке, и в списке. */
  icon?: React.ReactNode;
  /**
   * Пункт «ничего не выбрано». В списке он стоит под своим названием, а в
   * кнопке вместо него серая подсказка: полю без подписи снаружи больше
   * нечем сказать, что в нём выбирают.
   */
  empty?: boolean;
};

/**
 * Вид кнопки. `outline` — белое поле с рамкой, как в редакторе услуги;
 * `filled` — серое без рамки, как `FIELD` в профилях: рядом с такими полями
 * белая кнопка с рамкой читалась бы как элемент из другой формы.
 */
const TONES = {
  outline: {
    base: "border bg-white focus-visible:border-primary focus-visible:ring-1 focus-visible:ring-primary",
    open: "border-primary ring-1 ring-primary",
    closed: "border-[#d1d5db] hover:border-gray-400",
  },
  filled: {
    base: "focus-visible:bg-white focus-visible:ring-2 focus-visible:ring-primary md:min-h-0 md:text-sm",
    open: "bg-white ring-2 ring-primary",
    closed: "bg-[#f0f2f4]",
  },
} as const;

export function FormSelect<T extends string>({
  value,
  options,
  onChange,
  placeholder = "Выберите",
  ariaLabel,
  id: idProp,
  tone = "outline",
  className = "",
  searchable = false,
  searchPlaceholder = "Поиск",
}: {
  value: T;
  options: readonly FormSelectOption<T>[];
  onChange: (value: T) => void;
  placeholder?: string;
  /** Подпись для экранного диктора, когда `<label>` снаружи не связан с кнопкой. */
  ariaLabel?: string;
  id?: string;
  tone?: keyof typeof TONES;
  /** Классы кнопки сверх вида: например, жирность значения. */
  className?: string;
  /** Строка поиска над пунктами. */
  searchable?: boolean;
  searchPlaceholder?: string;
}) {
  const autoId = useId();
  const id = idProp ?? autoId;
  const listId = `${id}-list`;
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [upward, setUpward] = useState(false);
  // Высота окна по месту с выбранной стороны: открытое вверх над низко стоящим
  // полем иначе уходило за верхний край экрана.
  const [room, setRoom] = useState<number | null>(null);
  // Закрытый список невидим, но в полный рост: у формы внизу экрана он торчал за
  // край и давал прокрутку там, где содержимое помещалось. Когда закрытие
  // доиграло, список сжимается в ноль; при открытии рост возвращается сразу.
  const [parked, setParked] = useState(true);
  useEffect(() => {
    if (open) {
      setParked(false);
      return;
    }
    const timer = window.setTimeout(() => setParked(true), 200);
    return () => window.clearTimeout(timer);
  }, [open]);
  const boxRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");

  // Пункт «ничего не выбрано» при поиске прячется: его не ищут по названию.
  const needle = searchable ? searchKey(query) : "";
  const shown = needle
    ? options.filter((option) => !option.empty && searchKey(option.title).includes(needle))
    : options;

  const selected = options.findIndex((option) => option.value === value);
  const chosen = selected >= 0 ? options[selected] : null;
  const current = chosen?.empty ? null : chosen;

  const close = useCallback((returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) buttonRef.current?.focus();
  }, []);

  const onDismiss = useCallback(
    (reason: "outside" | "escape") => close(reason === "escape"),
    [close],
  );
  useDismiss(open, boxRef, onDismiss);
  // Окно шире кнопки (пояснениям нужно место), поэтому у правой колонки формы
  // оно открывается от правого края кнопки, а не уходит за край экрана.
  const align = usePopoverAlign(open, boxRef, panelRef);

  // Вверх или вниз — до кадра, по высоте списка и месту под кнопкой. Нижний
  // край — видимая область, а не экран: на телефоне её поджимает клавиатура.
  useLayoutEffect(() => {
    if (!open || !boxRef.current || !panelRef.current) return;
    const rect = boxRef.current.getBoundingClientRect();
    const viewport = window.visualViewport?.height ?? window.innerHeight;
    const need = panelRef.current.offsetHeight + 12;
    const below = viewport - rect.bottom;
    const up = below < need && rect.top > below;
    setUpward(up);
    setRoom(Math.max(160, Math.floor((up ? rect.top : below) - 12)));
  }, [open]);

  // Активный пункт держим в видимой части длинного списка.
  useLayoutEffect(() => {
    if (!open) return;
    document.getElementById(`${id}-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [open, active, id]);

  const openList = () => {
    setQuery("");
    setActive(Math.max(0, selected));
    setOpen(true);
  };

  // Фокус в окно, когда с него снят inert (видимым оно становится сразу, см. style).
  useEffect(() => {
    if (open) (searchable ? searchRef.current : listRef.current)?.focus();
  }, [open, searchable]);

  const choose = (index: number) => {
    const option = shown[index];
    if (!option) return;
    onChange(option.value);
    close(true);
  };

  const jumpToLetter = (key: string) => {
    const letter = key.toLocaleLowerCase("ru");
    const count = shown.length;
    for (let step = 1; step <= count; step += 1) {
      const index = (active + step) % count;
      if (shown[index].title.toLocaleLowerCase("ru").startsWith(letter)) {
        setActive(index);
        return true;
      }
    }
    return false;
  };

  const onListKey = (event: React.KeyboardEvent) => {
    const last = shown.length - 1;
    // В строке поиска пробел, Home и End — для текста, а не для списка.
    const typing = searchable && event.target === searchRef.current;
    if (event.key === "ArrowDown") setActive((i) => Math.min(last, i + 1));
    else if (event.key === "ArrowUp") setActive((i) => Math.max(0, i - 1));
    else if (!typing && event.key === "Home") setActive(0);
    else if (!typing && event.key === "End") setActive(last);
    else if (event.key === "Enter" || (!typing && event.key === " ")) choose(active);
    else if (event.key === "Tab") {
      close(false);
      return;
    } else if (typing) {
      return;
    } else if (event.key.length === 1 && !event.metaKey && !event.ctrlKey) {
      if (!jumpToLetter(event.key)) return;
    } else return;
    event.preventDefault();
  };

  return (
    <div ref={boxRef} className="relative">
      <button
        ref={buttonRef}
        id={id}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listId}
        aria-label={ariaLabel}
        onClick={() => (open ? close(false) : openList())}
        onKeyDown={(event) => {
          // Фокус уезжает в список только на следующем кадре: стрелка или Enter,
          // нажатые до того, пришли бы сюда и открыли список заново.
          if (open) {
            onListKey(event);
            return;
          }
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            openList();
          }
        }}
        className={`flex min-h-[46px] w-full items-center gap-2 rounded-lg px-4 py-2.5 text-left text-[15px] outline-none transition-[border-color,box-shadow,background-color] duration-fast ${
          TONES[tone].base
        } ${open ? TONES[tone].open : TONES[tone].closed} ${className}`}
      >
        {current?.icon ? (
          <span className="flex shrink-0 items-center text-gray-500">{current.icon}</span>
        ) : null}
        <span
          className={`min-w-0 flex-1 truncate ${current ? "text-[#111418]" : "text-[#9ca3af]"}`}
        >
          {current ? current.title : placeholder}
        </span>
        <Icon
          name="keyboard_arrow_down"
          className={`shrink-0 text-xl text-[#6b7280] transition-transform duration-fast ${
            open ? "rotate-180" : ""
          }`}
        />
      </button>

      <div
        ref={panelRef}
        aria-hidden={!open}
        inert={!open}
        onKeyDown={onListKey}
        // Открытое окно видимо сразу, а не с первого кадра перехода: скрытое не
        // принимает фокус, и строка поиска оставалась без него. Поэтому `visibility`
        // у открытого не анимируется; плавность появления — за прозрачностью, а
        // при закрытии скрытие по-прежнему ждёт конца перехода.
        style={
          open
            ? { transitionProperty: "opacity, scale, translate", maxHeight: room ?? undefined }
            : undefined
        }
        // Закрытое окно не шире кнопки: иначе в узкой колонке оно раздвигает
        // прокручиваемую шторку вбок, хотя его не видно.
        className={`absolute z-40 flex flex-col overflow-hidden ${
          !open && parked
            ? "max-h-0"
            : searchable
              ? "h-[min(26rem,55vh)]"
              : "max-h-[min(26rem,55vh)]"
        } ${open ? "w-[max(100%,20rem)]" : "w-full"} max-w-[calc(100vw-2rem)] ${
          align === "left" ? "left-0" : "right-0"
        } ${upward ? "bottom-full mb-1.5" : "top-full mt-1.5"} ${POPOVER_SURFACE} ${
          // Окно растёт от кнопки: вверх — от нижнего края, а не от верхнего.
          upward ? popoverMotion(open).replace("origin-top", "origin-bottom") : popoverMotion(open)
        }`}
      >
        {searchable ? (
          <div className="shrink-0 border-b border-gray-100 p-1.5">
            <div className="flex items-center gap-2 rounded-xl bg-[#f0f2f4] px-3">
              <Icon name="search" className="shrink-0 text-lg text-gray-500" />
              <input
                ref={searchRef}
                type="search"
                role="combobox"
                aria-expanded={open}
                aria-controls={listId}
                aria-autocomplete="list"
                aria-activedescendant={open && shown.length > 0 ? `${id}-${active}` : undefined}
                aria-label={searchPlaceholder}
                autoComplete="off"
                enterKeyHint="done"
                value={query}
                onChange={(event) => {
                  setQuery(event.target.value);
                  setActive(0);
                }}
                placeholder={searchPlaceholder}
                className="h-10 min-w-0 flex-1 border-0 bg-transparent p-0 text-base shadow-none outline-none ring-0 placeholder:text-gray-500 focus:border-0 focus:shadow-none focus:outline-none focus:ring-0 md:text-sm [&::-webkit-search-cancel-button]:hidden"
              />
            </div>
          </div>
        ) : null}
        <div
          ref={listRef}
          id={listId}
          role="listbox"
          tabIndex={-1}
          aria-labelledby={id}
          aria-activedescendant={
            open && !searchable && shown.length > 0 ? `${id}-${active}` : undefined
          }
          className={`flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain outline-none ${
            !open && parked ? "" : "p-1.5"
          }`}
        >
          {shown.length === 0 ? (
            <p className="px-3 py-3 text-sm text-neutral-text-secondary">Ничего не нашлось</p>
          ) : null}
          {shown.map((option, index) => {
            const isSelected = option.value === value;
            return (
              <div
                key={option.value}
                id={`${id}-${index}`}
                role="option"
                aria-selected={isSelected}
                onPointerEnter={() => setActive(index)}
                onClick={() => choose(index)}
                // `shrink-0`: список — flex-колонка с ограниченной высотой, и без
                // него пункты сжимались бы друг на друга вместо прокрутки.
                className={`flex min-h-11 shrink-0 cursor-pointer items-center gap-3 rounded-xl px-3 py-2 transition-colors duration-fast ${
                  index === active ? "bg-[#f0f2f4]" : ""
                }`}
              >
                {option.icon ? (
                  <span
                    className={`flex shrink-0 items-center ${
                      isSelected ? "text-primary" : "text-gray-500"
                    }`}
                  >
                    {option.icon}
                  </span>
                ) : null}
                <span className="min-w-0 flex-1">
                  <span
                    className={`block text-sm leading-5 ${
                      isSelected ? "font-bold text-primary" : "text-neutral-text"
                    }`}
                  >
                    {option.title}
                  </span>
                  {option.hint ? (
                    <span className="mt-0.5 block text-xs leading-4 text-neutral-text-secondary">
                      {option.hint}
                    </span>
                  ) : null}
                </span>
                <Icon
                  name="check"
                  className={`shrink-0 text-lg text-primary ${isSelected ? "opacity-100" : "opacity-0"}`}
                />
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
