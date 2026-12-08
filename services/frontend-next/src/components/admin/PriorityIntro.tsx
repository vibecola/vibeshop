"use client";

import { useState } from "react";

/**
 * Вводная карточка «Как работает приоритет» над очередью.
 *
 * Одна на компании и специалистов: различаются цвет, значок и текст, и они
 * приезжают пропами. На телефоне карточка свёрнута до заголовка: три строки
 * пояснения стояли между заголовком страницы и кнопкой «Добавить», и очередь
 * начиналась ниже первого экрана. Выше `md` она открыта всегда и кнопки
 * сворачивания там нет: место есть, а текст никому не мешает.
 *
 * Свёрнутое состояние приходит с сервера, а не выставляется хуком после
 * гидрации: карточка статична, скелетона перед ней нет, и `usePhone` показал
 * бы полный текст на первом кадре, а на втором убрал.
 */
export function PriorityIntro({
  frameClass,
  iconClass,
  icon,
  title,
  children,
}: {
  /** Рамка и фон секции. */
  frameClass: string;
  /** Цвет плитки значка. */
  iconClass: string;
  icon: string;
  title: string;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);

  return (
    <section className={`rounded-2xl border ${frameClass} px-4 py-3 sm:px-6 sm:py-5`}>
      <div className="flex items-start gap-4">
        <div
          className={`hidden size-11 shrink-0 items-center justify-center rounded-xl text-white shadow-sm sm:flex ${iconClass}`}
        >
          <span className="material-symbols-outlined text-[23px]">{icon}</span>
        </div>
        <div className="min-w-0 flex-1">
          <div className="relative flex min-h-10 items-center md:min-h-0">
            <h2 className="flex-1 text-base font-bold text-neutral-text">{title}</h2>
            {/* Кнопка накрывает всю строку заголовка, чтобы сворачивать можно
                было нажатием по названию, а не только по стрелке. */}
            <button
              type="button"
              aria-expanded={open}
              aria-label={open ? "Скрыть пояснение" : "Показать пояснение"}
              onClick={() => setOpen((value) => !value)}
              className="absolute inset-y-0 -right-2 flex w-full items-center justify-end pr-2 text-neutral-text-secondary md:hidden"
            >
              <span
                className={`material-symbols-outlined text-2xl transition-transform duration-base ease-settle ${
                  open ? "rotate-180" : ""
                }`}
              >
                expand_more
              </span>
            </button>
          </div>
          <p
            className={`mt-1 max-w-3xl text-sm leading-6 text-neutral-text-secondary ${
              open ? "" : "hidden md:block"
            }`}
          >
            {children}
          </p>
        </div>
      </div>
    </section>
  );
}
