"use client";

import { useEffect } from "react";

import { Icon } from "@/components/icons";
import { NavLink } from "@/components/cabinet/NavLink";
import { PageColumn } from "@/components/cabinet/PageColumn";
import { changelogFor, type ChangelogEntry } from "@/lib/changelog";
import { markWhatsNewRead, replayHref } from "@/lib/tour-progress";
import { TOURS, tourStartPath, type TourAudience, type TourFeatures } from "@/lib/tours";

/**
 * Страница «Что нового»: записи для этого кабинета, новые сверху.
 *
 * Одна на три кабинета: различается только `audience`, по которой лента
 * отбирается из `lib/changelog.ts`. Кнопка «Показать где» ведёт на адрес
 * подсказки с `?tour=`, и та запускается заново поверх экрана: страница не
 * пересказывает подсказку картинками, она её показывает.
 *
 * Открытие страницы гасит точку у ссылки в панели аккаунта: дата самой свежей
 * записи запоминается по устройству (`lib/tour-progress.ts`).
 */

const MONTHS = [
  "января",
  "февраля",
  "марта",
  "апреля",
  "мая",
  "июня",
  "июля",
  "августа",
  "сентября",
  "октября",
  "ноября",
  "декабря",
];

function formatDate(iso: string): string {
  const [year, month, day] = iso.split("-").map(Number);
  if (!year || !month || !day) return iso;
  const now = new Date();
  const suffix = year === now.getFullYear() ? "" : ` ${year}`;
  return `${day} ${MONTHS[month - 1]}${suffix}`;
}

export function ChangelogList({
  audience,
  features,
}: {
  audience: TourAudience;
  /** Открытые аккаунту разделы: запись о закрытом разделе не показывается. */
  features?: TourFeatures;
}) {
  const entries = changelogFor(audience, undefined, features);

  useEffect(() => {
    const latest = entries[0]?.date;
    if (latest) markWhatsNewRead(latest);
  }, [entries]);

  return (
    <PageColumn width="narrow">
      <div>
        <h1 className="text-2xl font-bold leading-tight tracking-tight text-neutral-text sm:text-3xl">
          Что нового
        </h1>
        <p className="mt-1 max-w-hint text-sm text-neutral-text-secondary">
          Что изменилось в кабинете и где это теперь. Здесь только то, что меняет привычные
          действия.
        </p>
      </div>

      {entries.length === 0 ? (
        <p className="rounded-xl border border-dashed border-gray-200 px-4 py-6 text-center text-sm text-neutral-text-secondary">
          Пока записей нет
        </p>
      ) : (
        <ol className="flex flex-col gap-3">
          {entries.map((entry) => (
            <li key={`${entry.date}-${entry.title}`}>
              <Entry entry={entry} audience={audience} />
            </li>
          ))}
        </ol>
      )}
    </PageColumn>
  );
}

function Entry({ entry, audience }: { entry: ChangelogEntry; audience: TourAudience }) {
  const tour = entry.tour ? TOURS.find((item) => item.id === entry.tour) : undefined;
  return (
    <article className="rounded-2xl border border-gray-200 bg-white p-4 md:p-5">
      <time
        dateTime={entry.date}
        className="text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary"
      >
        {formatDate(entry.date)}
      </time>
      <h2 className="mt-1 text-[17px] font-bold leading-snug text-neutral-text">{entry.title}</h2>
      <p className="mt-1.5 text-sm leading-relaxed text-neutral-text-secondary">{entry.body}</p>
      {tour || entry.href ? (
        <div className="mt-3 flex flex-wrap gap-2">
          {tour ? (
            // Обычная ссылка, а не переход роутером: подсказка читает `?tour=`
            // при монтировании каркаса, а переход внутри кабинета монтирует
            // его заново и так. Полная загрузка здесь надёжнее: адрес может
            // совпадать с текущим, и роутер не сделал бы ничего.
            <a
              href={replayHref(tourStartPath(tour, audience), tour.id)}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-primary px-3.5 text-[13px] font-bold text-white transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-[0.98]"
            >
              <Icon name="ads_click" className="text-[16px]" />
              Показать где
            </a>
          ) : null}
          {entry.href ? (
            <NavLink
              href={entry.href}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-gray-200 px-3.5 text-[13px] font-semibold text-neutral-text transition-[background-color,scale] duration-fast ease-settle hover:bg-gray-50 active:scale-[0.98]"
            >
              Открыть
              <Icon name="arrow_forward" className="text-[16px]" />
            </NavLink>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}
