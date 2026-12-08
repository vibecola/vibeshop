"use client";

import { Icon } from "@/components/icons";
import { buildPageRange } from "@/lib/products";

import { usePhone } from "./usePhone";

/**
 * Номера страниц под сеткой списка на широком экране.
 *
 * На телефоне списков с номерами нет: семь кнопок по 40px на 390px ширины
 * нажимались мимо, и там «дальше» это прокрутка ленты. На широком экране лента
 * мешает другому: до конкретного места в каталоге из пятисот товаров не
 * докрутить, а после возврата из карточки лента начинается сначала. Поэтому
 * списки товаров и работ разводят это по ширине (`usePhone`), а рисуют номера
 * этой одной разметкой.
 *
 * Админка ленты не заводит, и номера нужны ей и на телефоне. Там семь кнопок
 * не помещаются в строку и уезжали за край экрана, поэтому на телефоне вместо
 * них стоит «Назад · 3 из 241 · Далее»: две большие кнопки и место, где ты
 * сейчас. Выбор деревом (`usePhone`), а не медиазапросом: две копии кнопок
 * были бы двумя правдами о том, что можно нажать. В кабинете эта ветка не
 * видна: там на телефоне номеров нет вовсе.
 */
const MAX_VISIBLE_PAGES = 7;

export function Pagination({
  page,
  totalPages,
  onChange,
  className = "pt-8",
}: {
  page: number;
  totalPages: number;
  onChange: (page: number) => void;
  /** Отступ над номерами: у сетки кабинета свой, у экранов админки — `gap` колонки. */
  className?: string;
}) {
  const phone = usePhone();
  if (totalPages <= 1) return null;

  const arrow =
    "flex size-10 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors hover:bg-gray-100 disabled:pointer-events-none disabled:opacity-30 dark:text-gray-300 dark:hover:bg-gray-700";

  const step =
    "flex h-11 flex-1 items-center justify-center gap-1 rounded-lg border border-gray-200 bg-white text-sm font-semibold text-neutral-text transition-colors active:bg-gray-50 disabled:pointer-events-none disabled:opacity-40 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200";

  if (phone) {
    return (
      <nav aria-label="Страницы" className={`flex items-center gap-2 ${className}`}>
        <button
          type="button"
          onClick={() => onChange(page - 1)}
          disabled={page <= 1}
          className={step}
        >
          <Icon name="chevron_left" className="text-xl" />
          Назад
        </button>
        <span
          className="shrink-0 px-1 text-sm tabular-nums text-neutral-text-secondary"
          aria-current="page"
        >
          <span className="font-bold text-neutral-text dark:text-white">{page}</span> из{" "}
          {totalPages}
        </span>
        <button
          type="button"
          onClick={() => onChange(page + 1)}
          disabled={page >= totalPages}
          className={step}
        >
          Далее
          <Icon name="chevron_right" className="text-xl" />
        </button>
      </nav>
    );
  }

  return (
    <nav
      aria-label="Страницы"
      className={`flex flex-wrap items-center justify-center gap-1 ${className}`}
    >
      <button
        type="button"
        onClick={() => onChange(page - 1)}
        disabled={page <= 1}
        aria-label="Предыдущая страница"
        className={arrow}
      >
        <Icon name="chevron_left" className="text-xl" />
      </button>
      {buildPageRange(page, totalPages, MAX_VISIBLE_PAGES).map((item, index) =>
        item === "..." ? (
          <span key={`gap-${index}`} className="px-2 text-sm text-gray-400">
            …
          </span>
        ) : (
          <button
            key={item}
            type="button"
            onClick={() => onChange(item)}
            aria-current={item === page ? "page" : undefined}
            className={`size-10 rounded-lg text-sm tabular-nums transition-colors ${
              item === page
                ? "bg-primary font-bold text-white"
                : "text-neutral-text hover:bg-gray-100 dark:text-gray-300 dark:hover:bg-gray-700"
            }`}
          >
            {item}
          </button>
        ),
      )}
      <button
        type="button"
        onClick={() => onChange(page + 1)}
        disabled={page >= totalPages}
        aria-label="Следующая страница"
        className={arrow}
      >
        <Icon name="chevron_right" className="text-xl" />
      </button>
    </nav>
  );
}
