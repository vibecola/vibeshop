"use client";

import { useEffect, useId, useState } from "react";

import { FIELD } from "@/components/cabinet/sections";
import { Icon } from "@/components/icons";
import { WORK_NAME_MAX, suggestWorks, type WorkSuggestion } from "@/lib/master-works";

/**
 * Поле «Добавить работу»: подсказки из словаря и своя формулировка.
 *
 * Сначала словарь: работа из него находится клиентом и по соседним словам
 * («протекает кран» — алиас «Установки смесителя»), а своя формулировка —
 * только по тому, что написано. Поэтому «своими словами» стоит последней
 * строкой и появляется, когда среди подсказок нет того же названия.
 *
 * Подсказки открываются по фокусу, с пустым запросом: мастер чаще узнаёт свою
 * работу в списке, чем вспоминает, как она называется.
 */

type Props = {
  specializationId: number;
  /** Работы словаря, которые уже в прайсе: второй раз их не предлагаем. */
  takenWorkIds: number[];
  /** Свои формулировки группы — чтобы не добавить ту же строку дважды. */
  takenNames: string[];
  onPick: (source: WorkSuggestion | string) => void;
};

const key = (value: string) => value.trim().toLowerCase().replace(/ё/g, "е").replace(/\s+/g, " ");

export function WorkAdder({ specializationId, takenWorkIds, takenNames, onPick }: Props) {
  const inputId = useId();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [suggestions, setSuggestions] = useState<WorkSuggestion[]>([]);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    // Короткая пауза: запрос на каждую букву при быстром наборе — это пять
    // ответов, из которых нужен последний.
    const timer = window.setTimeout(() => {
      // Отмена посреди запроса — штатный исход набора, а не ошибка: без catch
      // она уходила необработанным AbortError (FRONTEND-57). Подсказки
      // необязательны, так что и прочий сбой просто оставляет прежние.
      suggestWorks(specializationId, query.trim(), controller.signal)
        .then((items) => {
          if (!controller.signal.aborted) setSuggestions(items);
        })
        .catch(() => {});
    }, 180);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [open, query, specializationId]);

  const typed = query.trim().replace(/\s+/g, " ");
  const shown = suggestions.filter((item) => !takenWorkIds.includes(item.work_id));
  const exact = suggestions.some((item) => key(item.name) === key(typed));
  const canAddOwn =
    typed.length >= 2 && !exact && !takenNames.some((name) => key(name) === key(typed));

  const pick = (source: WorkSuggestion | string) => {
    onPick(source);
    setQuery("");
    setOpen(false);
  };

  return (
    <div
      className="relative"
      onBlur={(event) => {
        // Фокус ушёл из блока целиком — список закрывается. Переход с поля на
        // строку списка не считается: иначе нажатие по подсказке закрывало бы
        // её раньше, чем сработает.
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false);
      }}
    >
      <label htmlFor={inputId} className="sr-only">
        Добавить работу
      </label>
      <div className="relative">
        <Icon
          name="add"
          className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xl text-gray-400"
        />
        <input
          id={inputId}
          type="text"
          value={query}
          maxLength={WORK_NAME_MAX}
          placeholder="Добавить работу"
          autoComplete="off"
          role="combobox"
          aria-expanded={open}
          aria-controls={`${inputId}-list`}
          onFocus={() => setOpen(true)}
          onChange={(event) => {
            setQuery(event.target.value);
            setOpen(true);
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") setOpen(false);
            if (event.key === "Enter") {
              event.preventDefault();
              // Enter берёт первую подсказку, а своё — только когда подсказок
              // нет: случайный Enter не должен плодить свои формулировки.
              if (shown.length > 0) pick(shown[0]);
              else if (canAddOwn) pick(typed);
            }
          }}
          className={`${FIELD} pl-10`}
        />
      </div>

      {open && (shown.length > 0 || canAddOwn) ? (
        <ul
          id={`${inputId}-list`}
          role="listbox"
          className="mt-1.5 max-h-72 overflow-y-auto rounded-xl border border-gray-200 bg-white py-1 shadow-sm"
        >
          {shown.map((item) => (
            <li key={item.work_id} role="option" aria-selected={false}>
              <button
                type="button"
                onClick={() => pick(item)}
                className="flex min-h-11 w-full items-center gap-2 px-3 py-2 text-left text-[15px] text-neutral-text transition-colors md:text-sm md:hover:bg-gray-50"
              >
                <span className="min-w-0 flex-1">{item.name}</span>
                <span className="shrink-0 text-[13px] text-neutral-text-secondary">
                  {item.unit_label}
                </span>
              </button>
            </li>
          ))}
          {canAddOwn ? (
            <li role="option" aria-selected={false}>
              <button
                type="button"
                onClick={() => pick(typed)}
                className="flex min-h-11 w-full items-center gap-2 px-3 py-2 text-left text-[15px] font-bold text-primary transition-colors md:text-sm md:hover:bg-primary/5"
              >
                <Icon name="edit" className="shrink-0 text-lg" />
                <span className="min-w-0 flex-1">Добавить «{typed}» своими словами</span>
              </button>
            </li>
          ) : null}
        </ul>
      ) : null}
    </div>
  );
}
