"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";

import { popoverMotion, POPOVER_SURFACE, useDismiss, usePopoverAlign } from "./popover";

/** Регистр и ё/е при поиске по списку не различаются. */
function searchKey(text: string): string {
  return text.toLowerCase().replace(/ё/g, "е");
}

/**
 * Отбор с одним значением: «Тип объекта» в журнале, «Стадия» в заказах.
 *
 * Свой список, а не `<select>`: системный рисует браузер, и ни вид, ни
 * появление у него не настроить — рядом с поиском и выбором действий он
 * раскрывался серым системным меню, а после выбора оставался в чёрной
 * прямоугольной рамке фокуса. Клавиатура как у системного: стрелки, Home/End,
 * Enter и пробел выбирают, Escape закрывает и возвращает фокус.
 *
 * Первый пункт — значение по умолчанию. Отбор, отличный от него, подсвечен,
 * как выбранная компания в заказах: из строки фильтров должно быть видно, что
 * выдача уже чем-то сужена.
 *
 * На телефоне список открывается шторкой, а не поповером (`usePhone`, дерево
 * другое, как везде в кабинете). Поповер под кнопкой в нижней трети экрана
 * упирался в нижнюю панель и клавиатуру, а строки в нём были ростом 40px при
 * пальце в 44. В шторке те же пункты стоят строками во всю ширину, и закрыть
 * её можно жестом. Выбор один и тот же: `choose` не знает, откуда нажали.
 *
 * `searchable` — для длинных списков (города: их больше тысячи). Сверху окна
 * строка поиска, фокус при открытии сразу в ней, стрелки и Enter работают из
 * неё же. Высота окна при этом постоянная: список, укоротившийся под вводом,
 * сжимал бы окно, и пункт уезжал бы из-под курсора.
 */
export function FilterSelect({
  label,
  value,
  options,
  anyLabel = "любой",
  searchable = false,
  onChange,
}: {
  label: string;
  value: string;
  options: readonly { value: string; label: string }[];
  /**
   * Подпись пункта «без отбора» с пустым значением, он встаёт первым. `null` —
   * такого пункта нет: у порядка сортировки «никакого» не бывает, и значение
   * по умолчанию — первое из `options`.
   */
  anyLabel?: string | null;
  searchable?: boolean;
  onChange: (value: string) => void;
}) {
  const id = useId();
  const phone = usePhone();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [term, setTerm] = useState("");
  const boxRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  const items = anyLabel === null ? options : [{ value: "", label: anyLabel }, ...options];
  const selected = Math.max(0, items.findIndex((item) => item.value === value));
  const narrowed = selected !== 0;

  const needle = searchKey(term.trim());
  const shown = needle ? items.filter((item) => searchKey(item.label).includes(needle)) : items;
  const shownSelected = shown.findIndex((item) => item.value === items[selected]?.value);

  const close = useCallback((returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) buttonRef.current?.focus();
  }, []);

  const onDismiss = useCallback(
    (reason: "outside" | "escape") => close(reason === "escape"),
    [close],
  );
  // Поповер живёт только на широком экране: на телефоне список в шторке, и
  // «нажали мимо» там ловит её затемнение.
  useDismiss(open && !phone, boxRef, onDismiss);
  const align = usePopoverAlign(open && !phone, boxRef, listRef);

  // Стрелками по длинному списку активный пункт уходит за край окна.
  useEffect(() => {
    if (!open || phone) return;
    document.getElementById(`${id}-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [open, phone, active, id]);

  const openList = () => {
    setTerm("");
    setActive(selected);
    setOpen(true);
    // Фокус в список после того, как он перестал быть inert.
    if (phone) return;
    requestAnimationFrame(() => {
      if (searchable) searchRef.current?.focus();
      else listRef.current?.focus();
      document.getElementById(`${id}-${selected}`)?.scrollIntoView({ block: "nearest" });
    });
  };

  const choose = (index: number) => {
    const item = shown[index];
    if (!item) return;
    onChange(item.value);
    close(true);
  };

  const onListKey = (event: React.KeyboardEvent, fromSearch = false) => {
    const last = shown.length - 1;
    if (event.key === "ArrowDown") setActive((i) => Math.min(last, i + 1));
    else if (event.key === "ArrowUp") setActive((i) => Math.max(0, i - 1));
    else if (event.key === "Home" && !fromSearch) setActive(0);
    else if (event.key === "End" && !fromSearch) setActive(last);
    else if (event.key === "Enter" || (event.key === " " && !fromSearch)) choose(active);
    else if (event.key === "Tab") {
      close(false);
      return;
    } else return;
    event.preventDefault();
  };

  const onTerm = (next: string) => {
    setTerm(next);
    setActive(0);
  };

  const empty = (
    <div className="flex min-h-10 items-center px-3 text-sm text-neutral-text-secondary">
      Ничего не нашлось
    </div>
  );

  return (
    <div ref={boxRef} className="relative w-full sm:w-auto">
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => (open ? close(false) : openList())}
        onKeyDown={(event) => {
          // Фокус уезжает в список только на следующем кадре. Стрелка или Enter,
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
        className={`flex h-10 w-full items-center gap-2 rounded-lg border px-3 text-sm shadow-sm outline-none transition-[border-color,box-shadow,background-color] duration-fast focus-visible:border-primary focus-visible:ring-2 focus-visible:ring-primary/25 sm:w-auto ${
          open
            ? "border-primary bg-white ring-2 ring-primary/15"
            : narrowed
              ? "border-primary bg-primary/[0.06]"
              : "border-neutral-border bg-white hover:border-gray-300"
        }`}
      >
        <span className="whitespace-nowrap text-neutral-text-secondary">{label}</span>
        <span className="min-w-0 flex-1 truncate text-left font-bold text-neutral-text sm:max-w-[14rem] sm:flex-none">
          {items[selected]?.label}
        </span>
        <Icon
          name="keyboard_arrow_down"
          className={`text-lg text-neutral-text-secondary transition-transform duration-fast ${
            open ? "rotate-180" : ""
          }`}
        />
      </button>

      {phone ? (
        <BottomSheet
          open={open}
          onClose={() => close(false)}
          title={label}
          toolbar={
            searchable ? (
              <SearchInput value={term} onChange={onTerm} label={label} phone />
            ) : undefined
          }
        >
          <div
            role="listbox"
            aria-label={label}
            className={`-mx-1 flex flex-col ${searchable ? "h-[60dvh]" : ""}`}
          >
            {shown.length === 0 ? empty : null}
            {shown.map((item, index) => {
              const isSelected = index === shownSelected;
              return (
                <button
                  key={item.value || "any"}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  onClick={() => choose(index)}
                  className={`flex min-h-12 shrink-0 items-center gap-3 rounded-xl px-3 text-left text-[15px] text-neutral-text transition-colors duration-fast active:bg-[#f0f2f4] ${
                    isSelected ? "font-bold" : ""
                  }`}
                >
                  <span className="min-w-0 flex-1">{item.label}</span>
                  <Icon
                    name="check"
                    className={`text-xl text-primary ${isSelected ? "opacity-100" : "opacity-0"}`}
                  />
                </button>
              );
            })}
          </div>
        </BottomSheet>
      ) : null}

      <div
        className={`absolute top-full z-30 mt-1.5 flex w-max min-w-full max-w-[calc(100vw-2rem)] flex-col p-1.5 ${
          searchable ? "h-[min(26rem,60vh)] sm:min-w-[18rem]" : "max-h-[min(26rem,60vh)]"
        } ${align === "left" ? "left-0" : "right-0"} ${POPOVER_SURFACE} ${popoverMotion(
          open && !phone,
        )} ${phone ? "hidden" : ""}`}
        aria-hidden={!open || phone}
        inert={!open || phone}
      >
        {searchable ? (
          <div className="shrink-0 pb-1.5">
            <SearchInput
              inputRef={searchRef}
              value={term}
              onChange={onTerm}
              label={label}
              activeId={open && shown.length ? `${id}-${active}` : undefined}
              listId={id}
              onKeyDown={(event) => onListKey(event, true)}
            />
          </div>
        ) : null}
        <div
          ref={listRef}
          id={id}
          role="listbox"
          tabIndex={-1}
          aria-label={label}
          aria-activedescendant={open && !searchable ? `${id}-${active}` : undefined}
          onKeyDown={(event) => onListKey(event)}
          className="flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain outline-none"
        >
          {shown.length === 0 ? empty : null}
          {shown.map((item, index) => {
            const isSelected = index === shownSelected;
            return (
              <div
                key={item.value || "any"}
                id={`${id}-${index}`}
                role="option"
                aria-selected={isSelected}
                onPointerEnter={() => setActive(index)}
                onClick={() => choose(index)}
                className={`flex min-h-10 shrink-0 cursor-pointer items-center gap-3 rounded-xl px-3 text-sm text-neutral-text transition-colors duration-fast ${
                  index === active ? "bg-[#f0f2f4]" : ""
                } ${isSelected ? "font-bold" : ""}`}
              >
                <span className="min-w-0 flex-1 whitespace-nowrap">{item.label}</span>
                <Icon
                  name="check"
                  className={`text-lg text-primary ${isSelected ? "opacity-100" : "opacity-0"}`}
                />
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function SearchInput({
  value,
  onChange,
  label,
  phone = false,
  inputRef,
  activeId,
  listId,
  onKeyDown,
}: {
  value: string;
  onChange: (value: string) => void;
  label: string;
  phone?: boolean;
  inputRef?: React.Ref<HTMLInputElement>;
  activeId?: string;
  listId?: string;
  onKeyDown?: (event: React.KeyboardEvent<HTMLInputElement>) => void;
}) {
  return (
    <div className="relative">
      <Icon
        name="search"
        className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-gray-400"
      />
      <input
        ref={inputRef}
        type="text"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={onKeyDown}
        placeholder="Поиск"
        aria-label={`Поиск: ${label}`}
        role="combobox"
        aria-expanded
        aria-controls={listId}
        aria-activedescendant={activeId}
        autoComplete="off"
        className={`block w-full rounded-lg border-none bg-[#f0f2f4] pl-9 pr-3 text-neutral-text outline-none transition-colors placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary ${
          phone ? "h-11 text-base" : "h-9 text-sm"
        }`}
      />
    </div>
  );
}
