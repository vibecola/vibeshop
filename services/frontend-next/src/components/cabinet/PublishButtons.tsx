"use client";

import type { ReactNode } from "react";

/**
 * Две кнопки сохранения редактора: товара и работы специалиста.
 *
 * Обе сохраняют, разница между ними — ответ на вопрос «показывать ли людям».
 * Переключателя состояния рядом нет: он был лишним шагом («переключить, потом
 * сохранить»), и на широком экране его убрали вслед за телефоном, чтобы
 * правило было одно на любую ширину.
 *
 *   новый            [ В черновик ][ Опубликовать ]
 *   правка, черновик [ Сохранить  ][ Опубликовать ]
 *   правка, опубл.   [ В черновик ][  Сохранить   ]
 *
 * Левая всегда сохраняет без публикации, правая делает главное. Гаснет та,
 * которой нечего делать: у черновика без правок сохранять нечего, а
 * публиковать есть что; у опубликованного наоборот, снять с публикации можно и
 * без единой правки.
 *
 * Подписи считаются от СОХРАНЁННОГО состояния, а не от формы: кнопка отвечает
 * на вопрос «что станет с тем, что уже лежит на сервере». Форма, смотрящая в
 * своё поле публикации, назвала бы кнопку «Сохранить» там, где сохранённого
 * ещё нет вовсе.
 *
 * Таблица живёт здесь одна: полоса телефона и шапка широкого экрана в двух
 * редакторах — это четыре места, и каждое своё правило разъехалось бы с
 * остальными на первой правке.
 */
type Props = {
  /** Есть ли уже сохранённая запись. */
  savedOnServer: boolean;
  /** Опубликована ли она сейчас на сервере. */
  savedPublished: boolean;
  /** Есть ли несохранённые правки. У новой записи — всегда да. */
  dirty: boolean;
  busy: boolean;
  /** Что показать на главной кнопке, пока идёт сохранение. */
  progress?: ReactNode;
  onSave: (publish: boolean) => void;
  /** `bar` — полоса телефона во всю ширину, `header` — ряд в шапке. */
  layout: "bar" | "header";
};

export function PublishButtons({
  savedOnServer,
  savedPublished,
  dirty,
  busy,
  progress,
  onSave,
  layout,
}: Props) {
  const bar = layout === "bar";
  return (
    <>
      <button
        type="button"
        onClick={() => onSave(false)}
        disabled={busy || (!dirty && !savedPublished)}
        className={`shrink-0 rounded-[10px] border border-[#d1d5db] bg-white font-bold whitespace-nowrap text-gray-700 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-white dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200 dark:hover:bg-gray-700 ${
          bar ? "h-12 w-[124px] text-[15px]" : "h-10 px-5 text-sm"
        }`}
      >
        {savedOnServer && !savedPublished ? "Сохранить" : "В черновик"}
      </button>
      <button
        type="button"
        onClick={() => onSave(true)}
        disabled={busy || (!dirty && savedPublished)}
        className={`bg-primary flex items-center justify-center gap-2 rounded-[10px] font-bold whitespace-nowrap text-white transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-primary ${
          bar ? "h-12 flex-1 text-[15px]" : "h-10 px-6 text-sm"
        }`}
      >
        {busy && progress ? progress : savedPublished ? "Сохранить" : "Опубликовать"}
      </button>
    </>
  );
}
