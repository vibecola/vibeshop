"use client";

import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";

import { popoverMotion, POPOVER_SURFACE, useDismiss } from "@/components/admin/popover";
import { Icon } from "@/components/icons";
import {
  addDays,
  addMonths,
  clampDay,
  dayLabel,
  dayParts,
  formatDay,
  isDayAllowed,
  isIsoDay,
  isMonthAllowed,
  isoDay,
  localToday,
  monthGrid,
  MONTHS,
  MONTHS_SHORT,
  monthTitle,
  weekdayIndex,
  WEEKDAYS,
  type DayFormat,
} from "@/lib/calendar";

/**
 * Поле даты с календарём. Один на оба кабинета и админку.
 *
 * Свой календарь, а не `<input type="date">`, по той же причине, что
 * `FormSelect` вместо `<select>`: системный рисует браузер. У Chrome, Safari и
 * Firefox он разный, на телефоне это колесо ОС, и ни вид, ни первый день
 * недели, ни подпись «сегодня» ему не задать. Окно, движение и закрытие — те
 * же, что у списков (`components/admin/popover`).
 *
 * Значение — строка `YYYY-MM-DD`, пустая строка значит «не выбрано»: ровно то,
 * что отдавало системное поле, поэтому замена не трогает ни состояние экранов,
 * ни запросы.
 *
 * Клавиатура как в образце ARIA для выбора даты: стрелки ходят по дням и
 * неделям, Home/End — к краям недели, PageUp/PageDown листают месяц (с Shift —
 * год), Enter и пробел выбирают, Escape закрывает и возвращает фокус на поле.
 * Фокус стоит на самом дне, а не на окне: так диктор читает день, на котором
 * стоит человек.
 *
 * Сетка появляется в разметке с первым открытием, а не сразу: «сегодня» на
 * сервере и в браузере у полуночи разные, и гидрация спорила бы о том, какой
 * день подчёркнут.
 */

/**
 * Вид кнопки. `outline` и `filled` повторяют `FormSelect`: поле формы и поле
 * профиля. `compact` — строка отборов админки, высоту задаёт экран.
 * `bare` — без рамки и фона, когда рамку уже рисует обёртка экрана.
 */
const TONES = {
  outline: {
    base: "min-h-[46px] rounded-lg border bg-white px-4 py-2.5 text-[15px] focus-visible:border-primary focus-visible:ring-1 focus-visible:ring-primary",
    open: "border-primary ring-1 ring-primary",
    closed: "border-[#d1d5db] hover:border-gray-400",
  },
  filled: {
    base: "min-h-[46px] rounded-lg px-4 py-2.5 text-[15px] focus-visible:bg-white focus-visible:ring-2 focus-visible:ring-primary md:min-h-0 md:text-sm",
    open: "bg-white ring-2 ring-primary",
    closed: "bg-[#f0f2f4]",
  },
  compact: {
    base: "rounded-lg border bg-white px-3 text-sm focus-visible:border-primary focus-visible:ring-1 focus-visible:ring-primary",
    open: "border-primary ring-1 ring-primary",
    closed: "border-neutral-border hover:border-gray-400",
  },
  bare: {
    base: "rounded-md bg-transparent focus-visible:ring-2 focus-visible:ring-primary",
    open: "",
    closed: "",
  },
} as const;

type View = "days" | "months";

/** Зазор от края экрана, ближе которого окно не подходит. */
const EDGE_MARGIN = 12;

export function DateField({
  value,
  onChange,
  min,
  max,
  today: todayProp,
  range,
  label,
  placeholder = "Выберите дату",
  format,
  clearable = false,
  icon,
  id: idProp,
  ariaLabel,
  ariaInvalid,
  ariaDescribedBy,
  tone = "outline",
  className = "",
  wrapperClassName = "",
}: {
  /** `YYYY-MM-DD` или пустая строка. */
  value: string;
  onChange: (value: string) => void;
  /** Границы включительно. Дни за ними видны, но не нажимаются. */
  min?: string | null;
  max?: string | null;
  /** «Сегодня», если у экрана свой пояс (скидки считают по Москве). */
  today?: string;
  /**
   * Второй конец периода у парных полей «с — по»: дни между концами
   * подкрашены, и видно, какой отрезок получится.
   */
  range?: { from?: string | null; to?: string | null };
  /** Короткая подпись внутри кнопки перед значением: «с», «по». */
  label?: string;
  placeholder?: string;
  /** По умолчанию словами в формах и цифрами в отборах. */
  format?: DayFormat;
  /** Показывать «Очистить»: у отборов дата необязательна. */
  clearable?: boolean;
  /** Значок календаря в кнопке. По умолчанию есть везде, кроме `bare`. */
  icon?: boolean;
  id?: string;
  ariaLabel?: string;
  ariaInvalid?: boolean;
  ariaDescribedBy?: string;
  tone?: keyof typeof TONES;
  /** Классы кнопки сверх вида: высота, жирность, тень. */
  className?: string;
  /** Классы обёртки: ширина поля в строке. */
  wrapperClassName?: string;
}) {
  const autoId = useId();
  const id = idProp ?? autoId;
  const panelId = `${id}-calendar`;
  const selected = isIsoDay(value) ? value : null;

  const [open, setOpen] = useState(false);
  const [ready, setReady] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [view, setView] = useState<View>("days");
  const [today, setToday] = useState("");
  const [active, setActive] = useState("");
  const [cursor, setCursor] = useState({ year: 1970, month: 0 });
  const [slide, setSlide] = useState(0);
  const [upward, setUpward] = useState(false);
  const [offset, setOffset] = useState(0);

  const boxRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  /** Фокус на день ставится только после хода с клавиатуры и открытия. */
  const wantFocus = useRef(false);

  const dayId = (day: string) => `${id}-${day}`;

  const close = useCallback((returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) buttonRef.current?.focus();
  }, []);

  const onDismiss = useCallback(
    (reason: "outside" | "escape") => close(reason === "escape"),
    [close],
  );
  useDismiss(open, boxRef, onDismiss);

  // Место окна — до кадра, по его размеру и положению кнопки. Вверх, если
  // снизу не помещается; нижний край — видимая область: на телефоне её
  // поджимает клавиатура. По горизонтали окно сдвигается ровно настолько,
  // чтобы не выйти за экран: выбора «слева или справа», как у списков, мало —
  // окно шире узкого поля отбора, и на телефоне оно не помещалось ни так, ни так.
  useLayoutEffect(() => {
    if (!open || !boxRef.current || !panelRef.current) return;
    const rect = boxRef.current.getBoundingClientRect();
    const viewport = window.visualViewport?.height ?? window.innerHeight;
    const need = panelRef.current.offsetHeight + EDGE_MARGIN;
    const below = viewport - rect.bottom;
    setUpward(below < need && rect.top > below);

    const width = document.documentElement.clientWidth;
    const farthest = Math.max(EDGE_MARGIN, width - EDGE_MARGIN - panelRef.current.offsetWidth);
    setOffset(Math.min(Math.max(rect.left, EDGE_MARGIN), farthest) - rect.left);
  }, [open]);

  // Закрытое окно уходит из раскладки (`hidden`), как только доиграет уход.
  // Просто невидимое, оно продолжало занимать место: у поля в правой половине
  // телефона окно шириной 300px торчало за край и давало странице
  // горизонтальную прокрутку. Появление из `display: none` играет
  // `@starting-style` (`starting:`), там, где браузер его не знает, окно
  // просто встаёт на место.
  useEffect(() => {
    if (open || !mounted) return;
    const timer = setTimeout(() => setMounted(false), 200);
    return () => clearTimeout(timer);
  }, [open, mounted]);

  const grid = useMemo(() => monthGrid(cursor.year, cursor.month), [cursor]);

  /**
   * День, на который попадает Tab. Обычно это активный, но стрелки в шапке
   * листают месяц, не трогая его: тогда это первый разрешённый день на виду.
   */
  const tabDay = useMemo(() => {
    const inMonth = (day: string) => dayParts(day).month === cursor.month;
    if (active && inMonth(active)) return active;
    return grid.find((day) => inMonth(day) && isDayAllowed(day, min, max)) ?? grid[0];
  }, [active, cursor.month, grid, min, max]);

  useEffect(() => {
    if (!open || view !== "days" || !wantFocus.current) return;
    wantFocus.current = false;
    // Следующей задачей: в момент открытия окно ещё скрыто (`invisible`), и
    // фокус на скрытое браузер не ставит. Таймер, а не кадр: во вкладке без
    // кадров (фон, автотест) `requestAnimationFrame` не приходит вовсе. Он не
    // отменяется намеренно: одноразовый, а день к этому времени уже в разметке.
    const target = `${id}-${tabDay}`;
    setTimeout(() => document.getElementById(target)?.focus({ preventScroll: true }), 0);
  }, [open, view, tabDay, id]);

  const openPanel = () => {
    const now = todayProp ?? localToday();
    const start = clampDay(selected ?? now, min, max);
    const { year, month } = dayParts(start);
    setToday(now);
    setActive(start);
    setCursor({ year, month });
    setView("days");
    setSlide(0);
    setReady(true);
    setMounted(true);
    wantFocus.current = true;
    setOpen(true);
  };

  const showMonth = (year: number, month: number) => {
    const next = dayParts(isoDay(year, month, 1));
    const delta = (next.year - cursor.year) * 12 + (next.month - cursor.month);
    if (delta === 0) return;
    setSlide(delta > 0 ? 1 : -1);
    setCursor({ year: next.year, month: next.month });
  };

  const moveTo = (day: string) => {
    const next = clampDay(day, min, max);
    const { year, month } = dayParts(next);
    wantFocus.current = true;
    setActive(next);
    showMonth(year, month);
  };

  const choose = (day: string) => {
    if (!isDayAllowed(day, min, max)) return;
    onChange(day);
    close(true);
  };

  const onGridKey = (event: React.KeyboardEvent) => {
    const from = tabDay;
    let next: string | null = null;
    if (event.key === "ArrowLeft") next = addDays(from, -1);
    else if (event.key === "ArrowRight") next = addDays(from, 1);
    else if (event.key === "ArrowUp") next = addDays(from, -7);
    else if (event.key === "ArrowDown") next = addDays(from, 7);
    else if (event.key === "Home") next = addDays(from, -weekdayIndex(from));
    else if (event.key === "End") next = addDays(from, 6 - weekdayIndex(from));
    else if (event.key === "PageUp") next = addMonths(from, event.shiftKey ? -12 : -1);
    else if (event.key === "PageDown") next = addMonths(from, event.shiftKey ? 12 : 1);
    if (next === null) return;
    event.preventDefault();
    moveTo(next);
  };

  const shown = selected ? formatDay(selected, format ?? defaultFormat(tone)) : null;
  const withIcon = icon ?? tone !== "bare";
  const canClear = clearable && selected !== null;
  const todayAllowed = today !== "" && isDayAllowed(today, min, max);
  const prevAllowed = isMonthAllowed(
    view === "days" ? cursor.year : cursor.year - 1,
    view === "days" ? cursor.month - 1 : 11,
    min,
    max,
  );
  const nextAllowed = isMonthAllowed(
    view === "days" ? cursor.year : cursor.year + 1,
    view === "days" ? cursor.month + 1 : 0,
    min,
    max,
  );
  const step = (direction: 1 | -1) => {
    if (view === "days") showMonth(cursor.year, cursor.month + direction);
    else setCursor((prev) => ({ ...prev, year: prev.year + direction }));
  };

  return (
    <div
      ref={boxRef}
      className={`relative ${wrapperClassName}`}
      onBlur={(event) => {
        // Tab увёл фокус из окна: оно больше не нужно. Нажатие мимо ловит
        // `useDismiss`, у него `relatedTarget` пустой.
        const next = event.relatedTarget as Node | null;
        if (open && next && !boxRef.current?.contains(next)) close(false);
      }}
    >
      <button
        ref={buttonRef}
        id={id}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={ariaLabel ? `${ariaLabel}${shown ? `: ${shown}` : ""}` : undefined}
        aria-invalid={ariaInvalid || undefined}
        aria-describedby={ariaDescribedBy}
        onClick={() => (open ? close(false) : openPanel())}
        onKeyDown={(event) => {
          if (!open && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
            event.preventDefault();
            openPanel();
          }
        }}
        className={`flex w-full items-center gap-2 text-left outline-none transition-[border-color,box-shadow,background-color] duration-fast ${
          TONES[tone].base
        } ${open ? TONES[tone].open : TONES[tone].closed} ${canClear ? "pr-9" : ""} ${className}`}
      >
        {withIcon ? (
          <Icon
            name="calendar_month"
            className={`shrink-0 text-lg transition-colors duration-fast ${
              open ? "text-primary" : "text-[#6b7280]"
            }`}
          />
        ) : null}
        {label ? <span className="shrink-0 font-normal text-neutral-text-secondary">{label}</span> : null}
        <span
          className={`min-w-0 flex-1 truncate tabular-nums ${
            shown ? "text-[#111418]" : "font-normal text-[#9ca3af]"
          }`}
        >
          {shown ?? placeholder}
        </span>
      </button>

      {canClear ? (
        <button
          type="button"
          aria-label="Очистить дату"
          onClick={() => {
            onChange("");
            close(false);
          }}
          className="absolute right-1.5 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-full text-[#9ca3af] outline-none transition-colors duration-fast hover:bg-[#f0f2f4] hover:text-neutral-text focus-visible:ring-2 focus-visible:ring-primary"
        >
          <Icon name="close" className="text-base" />
        </button>
      ) : null}

      <div
        ref={panelRef}
        id={panelId}
        role="dialog"
        aria-label={ariaLabel ?? "Выбор даты"}
        aria-hidden={!open}
        inert={!open}
        style={{ left: offset }}
        className={`absolute z-40 w-[19rem] max-w-[calc(100vw-1.5rem)] select-none p-3 text-neutral-text starting:-translate-y-1 starting:scale-[0.98] starting:opacity-0 ${
          mounted ? "" : "hidden"
        } ${upward ? "bottom-full mb-1.5" : "top-full mt-1.5"} ${POPOVER_SURFACE} ${
          upward ? popoverMotion(open).replace("origin-top", "origin-bottom") : popoverMotion(open)
        }`}
      >
        {ready ? (
          <>
            <div className="flex items-center gap-1">
              <NavButton
                label={view === "days" ? "Предыдущий месяц" : "Предыдущий год"}
                icon="chevron_left"
                disabled={!prevAllowed}
                onClick={() => step(-1)}
              />
              <button
                type="button"
                aria-label={
                  view === "days"
                    ? `${monthTitle(cursor.year, cursor.month)}, выбрать месяц`
                    : "Вернуться к дням"
                }
                onClick={() => setView(view === "days" ? "months" : "days")}
                className="flex h-9 min-w-0 flex-1 items-center justify-center gap-1 rounded-lg text-[15px] font-bold outline-none transition-colors duration-fast hover:bg-[#f0f2f4] focus-visible:ring-2 focus-visible:ring-primary"
              >
                <span className="truncate">
                  {view === "days" ? monthTitle(cursor.year, cursor.month) : cursor.year}
                </span>
                <Icon
                  name="keyboard_arrow_down"
                  className={`shrink-0 text-lg text-[#6b7280] transition-transform duration-fast ${
                    view === "months" ? "rotate-180" : ""
                  }`}
                />
              </button>
              <NavButton
                label={view === "days" ? "Следующий месяц" : "Следующий год"}
                icon="chevron_right"
                disabled={!nextAllowed}
                onClick={() => step(1)}
              />
            </div>

            {/* Высота одна на оба вида: шесть недель и строка дней недели. */}
            <div className="mt-2 h-[268px] overflow-hidden">
              {view === "days" ? (
                <div
                  key={`${cursor.year}-${cursor.month}`}
                  className={slide === 0 ? "" : "calendar-page"}
                  style={{ "--calendar-from": `${slide * 10}px` } as React.CSSProperties}
                >
                  <div className="grid h-7 grid-cols-7" aria-hidden="true">
                    {WEEKDAYS.map((name, index) => (
                      <span
                        key={name}
                        className={`flex items-center justify-center text-[11px] font-bold uppercase tracking-wide ${
                          index > 4 ? "text-red-400" : "text-[#9ca3af]"
                        }`}
                      >
                        {name}
                      </span>
                    ))}
                  </div>
                  <div className="grid grid-cols-7" onKeyDown={onGridKey}>
                    {grid.map((day) => {
                      const { month, day: number } = dayParts(day);
                      const outside = month !== cursor.month;
                      const allowed = isDayAllowed(day, min, max);
                      const isSelected = day === selected;
                      const isToday = day === today;
                      const band = bandOf(day, range, selected);
                      return (
                        <div key={day} className="relative flex h-10 items-center justify-center">
                          {band ? (
                            <span aria-hidden="true" className={`absolute inset-x-0 inset-y-0.5 ${band}`} />
                          ) : null}
                          <button
                            id={dayId(day)}
                            type="button"
                            tabIndex={day === tabDay ? 0 : -1}
                            aria-label={dayLabel(day)}
                            aria-pressed={isSelected}
                            aria-current={isToday ? "date" : undefined}
                            aria-disabled={!allowed || undefined}
                            onClick={() => choose(day)}
                            className={`relative flex size-9 items-center justify-center rounded-full text-sm tabular-nums outline-none transition-[background-color,color,scale] duration-fast focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-1 ${dayTone(
                              { allowed, isSelected, isToday, outside },
                            )}`}
                          >
                            {number}
                            {isToday && !isSelected ? (
                              <span className="absolute bottom-1 size-1 rounded-full bg-primary" />
                            ) : null}
                          </button>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ) : (
                <div className="calendar-page grid h-full grid-cols-3 grid-rows-4 gap-1.5">
                  {MONTHS_SHORT.map((name, month) => {
                    const allowed = isMonthAllowed(cursor.year, month, min, max);
                    const current =
                      selected !== null &&
                      dayParts(selected).year === cursor.year &&
                      dayParts(selected).month === month;
                    const now =
                      today !== "" &&
                      dayParts(today).year === cursor.year &&
                      dayParts(today).month === month;
                    return (
                      <button
                        key={name}
                        type="button"
                        disabled={!allowed}
                        aria-label={`${MONTHS[month]} ${cursor.year}`}
                        aria-pressed={current}
                        onClick={() => {
                          setSlide(0);
                          setCursor({ year: cursor.year, month });
                          setView("days");
                          wantFocus.current = true;
                        }}
                        className={`rounded-xl text-sm capitalize outline-none transition-[background-color,color,scale] duration-fast focus-visible:ring-2 focus-visible:ring-primary ${
                          current
                            ? "bg-primary font-bold text-white"
                            : allowed
                              ? `hover:bg-[#f0f2f4] active:scale-95 ${now ? "font-bold text-primary" : ""}`
                              : "cursor-not-allowed text-[#d1d5db]"
                        }`}
                      >
                        {name}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            {todayAllowed || canClear ? (
              <div className="mt-2 flex items-center justify-between border-t border-neutral-border/70 pt-2">
                {todayAllowed ? (
                  <button
                    type="button"
                    onClick={() => choose(today)}
                    className="h-8 rounded-lg px-2.5 text-[13px] font-bold text-primary outline-none transition-colors duration-fast hover:bg-primary/[0.08] focus-visible:ring-2 focus-visible:ring-primary"
                  >
                    Сегодня
                  </button>
                ) : (
                  <span />
                )}
                {canClear ? (
                  <button
                    type="button"
                    onClick={() => {
                      onChange("");
                      close(true);
                    }}
                    className="h-8 rounded-lg px-2.5 text-[13px] font-bold text-neutral-text-secondary outline-none transition-colors duration-fast hover:bg-[#f0f2f4] focus-visible:ring-2 focus-visible:ring-primary"
                  >
                    Очистить
                  </button>
                ) : null}
              </div>
            ) : null}
          </>
        ) : null}
      </div>
    </div>
  );
}

function defaultFormat(tone: keyof typeof TONES): DayFormat {
  return tone === "outline" || tone === "filled" ? "long" : "numeric";
}

function dayTone({
  allowed,
  isSelected,
  isToday,
  outside,
}: {
  allowed: boolean;
  isSelected: boolean;
  isToday: boolean;
  outside: boolean;
}): string {
  if (isSelected) return "bg-primary font-bold text-white shadow-[0_2px_8px_rgba(19,127,236,0.35)]";
  if (!allowed) return "cursor-not-allowed text-[#d1d5db]";
  const text = isToday ? "font-bold text-primary" : outside ? "text-[#9ca3af]" : "";
  return `hover:bg-[#f0f2f4] active:scale-90 ${text}`;
}

/**
 * Полоса периода под днём: сплошная между концами, со скруглением на концах.
 * Конец, которого у пары ещё нет, берётся из выбранного в этом поле дня.
 */
function bandOf(
  day: string,
  range: { from?: string | null; to?: string | null } | undefined,
  selected: string | null,
): string {
  if (!range) return "";
  const from = range.from || selected;
  const to = range.to || selected;
  if (!from || !to || from >= to || day < from || day > to) return "";
  if (day === from) return "rounded-l-full bg-primary/10";
  if (day === to) return "rounded-r-full bg-primary/10";
  return "bg-primary/10";
}

function NavButton({
  label,
  icon,
  disabled,
  onClick,
}: {
  label: string;
  icon: "chevron_left" | "chevron_right";
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className="flex size-9 shrink-0 items-center justify-center rounded-full text-[#6b7280] outline-none transition-[background-color,color,scale] duration-fast hover:bg-[#f0f2f4] hover:text-neutral-text focus-visible:ring-2 focus-visible:ring-primary active:scale-90 disabled:cursor-not-allowed disabled:text-[#d1d5db] disabled:hover:bg-transparent"
    >
      <Icon name={icon} className="text-xl" />
    </button>
  );
}
