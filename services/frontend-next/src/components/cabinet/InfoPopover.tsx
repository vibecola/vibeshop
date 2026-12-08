"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

/**
 * Кружок «?» с всплывающей подсказкой — порт initInfoPopovers из
 * edit-product.js.
 *
 * Открытая подсказка закрывается кликом снаружи, Escape и открытием соседней.
 * В оригинале за «только одна открыта» отвечала переменная в замыкании на всю
 * страницу; здесь каждый поповер закрывается сам, услышав клик по документу, —
 * результат тот же, а общего состояния между несвязанными компонентами нет.
 *
 * **Рисуется своими классами, а не правилами из чужого файла.** Кружок и панель
 * жили в `app/product-editor.css`, а тот подключается импортом из
 * `ProductEditor` и только им. На экране проекта специалиста, где стоит тот же
 * компонент, стилей просто не было: «?» выходил голым знаком, а подсказка —
 * строкой текста без фона, которая переносилась внутри заголовка и просвечивала
 * страницу между букв. Компонент, живущий на двух экранах, не имеет права
 * зависеть от того, какой из них подключил свою таблицу стилей.
 *
 * Панель прибита к кружку, а кружок стоит где угодно в строке заголовка,
 * поэтому центрирование по нему на узком экране вывешивает её за край. Сдвиг
 * считается после открытия по замеру: `left`/`right` панели загоняются в
 * видимую область, а стрелка уезжает на столько же обратно, чтобы остаться под
 * кружком. Расчёт держится в состоянии одним числом и пересчитывается только на
 * открытие: сдвиг меняет ту самую рамку, по которой считался.
 */

/** Зазор от края экрана, ниже которого панель не подходит. */
const VIEWPORT_MARGIN = 12;

export function InfoPopover({
  label,
  children,
  width,
  small,
}: {
  /** Что читает скринридер вместо знака вопроса. */
  label: string;
  children: React.ReactNode;
  width?: number;
  small?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [shift, setShift] = useState(0);
  const ref = useRef<HTMLSpanElement>(null);
  const panelRef = useRef<HTMLSpanElement>(null);
  const id = useId();

  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: MouseEvent) {
      if (!ref.current?.contains(event.target as Node)) setOpen(false);
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("click", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("click", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  // Замер до кадра, а не после: панель, показанная за краем экрана и
  // прыгнувшая на место, читается как рывок.
  useLayoutEffect(() => {
    if (!open) {
      setShift(0);
      return;
    }
    const panel = panelRef.current;
    if (!panel) return;
    const rect = panel.getBoundingClientRect();
    if (rect.left < VIEWPORT_MARGIN) {
      setShift(VIEWPORT_MARGIN - rect.left);
    } else if (rect.right > window.innerWidth - VIEWPORT_MARGIN) {
      setShift(window.innerWidth - VIEWPORT_MARGIN - rect.right);
    }
  }, [open]);

  return (
    <span
      ref={ref}
      role="button"
      tabIndex={0}
      aria-label={label}
      aria-expanded={open}
      aria-controls={open ? id : undefined}
      style={small ? { width: 15, height: 15, fontSize: 10 } : undefined}
      onClick={(event) => {
        event.preventDefault();
        event.stopPropagation();
        setOpen((prev) => !prev);
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          event.stopPropagation();
          setOpen((prev) => !prev);
        }
      }}
      className="relative inline-flex size-[18px] shrink-0 cursor-pointer select-none items-center justify-center rounded-full border-[1.5px] border-slate-300 bg-slate-50 text-[12px] font-bold leading-none text-slate-400 transition-colors hover:border-primary hover:bg-[#f0f6fe] hover:text-primary aria-expanded:border-primary aria-expanded:bg-[#f0f6fe] aria-expanded:text-primary dark:border-gray-600 dark:bg-gray-700 dark:text-gray-400 dark:hover:bg-[#1e3a5f] dark:hover:text-[#60a5fa] dark:aria-expanded:bg-[#1e3a5f] dark:aria-expanded:text-[#60a5fa]"
    >
      ?
      {open ? (
        <span
          ref={panelRef}
          id={id}
          style={{
            width,
            transform: `translateX(calc(-50% + ${shift}px))`,
          }}
          onClick={(event) => event.stopPropagation()}
          className="absolute left-1/2 top-[calc(100%+8px)] z-50 block w-[300px] max-w-[calc(100vw-2rem)] rounded-xl border border-gray-200 bg-white p-4 text-left text-[13px] font-normal normal-case leading-relaxed tracking-normal text-gray-700 shadow-[0_8px_24px_rgba(0,0,0,0.1),0_2px_6px_rgba(0,0,0,0.06)] dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300"
        >
          {/* Стрелка уезжает на сдвиг панели обратно: панель встаёт по краю
              экрана, а показывать она обязана на кружок. */}
          <span
            aria-hidden="true"
            style={{ left: `calc(50% - ${shift}px)` }}
            className="absolute -top-[6px] size-[10px] -translate-x-1/2 rotate-45 border-l border-t border-gray-200 bg-white dark:border-gray-700 dark:bg-gray-800"
          />
          {children}
        </span>
      ) : null}
    </span>
  );
}
