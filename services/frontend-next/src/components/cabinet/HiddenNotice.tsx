"use client";

import { Icon } from "@/components/icons";
import { REASON_COPY, type HiddenReason } from "@/lib/visibility";

export type HiddenNoticeItem = {
  reason: HiddenReason;
  /** Действие ссылкой: профиль, раскладка папок, поддержка. */
  href?: string;
  /** Действие на месте: открыть выбор категории в той же карточке. */
  onAction?: () => void;
};

/**
 * «Покупатели этого не видят, и вот почему»: баннер над списком и объяснение в
 * карточке товара или работы.
 *
 * Одна рамка на оба места, потому что говорят они об одном и том же. Причина
 * печатается целиком: что происходит, что сделать и кнопка, если сделать можно
 * отсюда. Слова берутся из `lib/visibility.ts`, своих у экрана нет.
 *
 * Жёлтая, а не красная: ничего не сломано и ничего не потеряно, товар просто
 * ждёт. Красный на этом месте читался бы как ошибка, которую надо срочно
 * чинить, а у половины причин («компания на проверке») делать нечего.
 */
export function HiddenNotice({
  title,
  lead,
  items,
}: {
  title: string;
  lead?: string;
  items: HiddenNoticeItem[];
}) {
  if (items.length === 0) return null;

  return (
    <div
      role="status"
      className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-3 md:px-4 md:py-3.5 dark:border-amber-900/60 dark:bg-amber-950/30"
    >
      <Icon name="visibility_off" className="mt-px shrink-0 text-xl text-amber-500" />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-bold leading-snug text-amber-900 dark:text-amber-200">
          {title}
        </p>
        {lead ? (
          <p className="mt-0.5 text-[13px] leading-snug text-amber-800 md:text-sm dark:text-amber-300">
            {lead}
          </p>
        ) : null}

        <ul className="mt-2 flex flex-col">
          {items.map((item) => {
            const copy = REASON_COPY[item.reason];
            const hasAction = !!copy.actionLabel && (!!item.href || !!item.onAction);
            return (
              <li
                key={item.reason}
                className="border-t border-amber-200/80 py-2.5 last:pb-0.5 dark:border-amber-900/50"
              >
                <p className="text-[13px] font-semibold leading-snug text-amber-900 md:text-sm dark:text-amber-200">
                  {copy.title}
                </p>
                <p className="mt-0.5 text-[13px] leading-snug text-amber-800 md:text-sm dark:text-amber-300">
                  {copy.text} {copy.fix}
                </p>
                {hasAction ? (
                  item.href ? (
                    <a
                      href={item.href}
                      className="mt-2 inline-flex h-9 items-center rounded-lg bg-white px-3 text-[13px] font-bold text-amber-900 ring-1 ring-inset ring-amber-300 transition-colors hover:bg-amber-100 dark:bg-transparent dark:text-amber-200 dark:ring-amber-800"
                    >
                      {copy.actionLabel}
                    </a>
                  ) : (
                    <button
                      type="button"
                      onClick={item.onAction}
                      className="mt-2 inline-flex h-9 items-center rounded-lg bg-white px-3 text-[13px] font-bold text-amber-900 ring-1 ring-inset ring-amber-300 transition-colors hover:bg-amber-100 dark:bg-transparent dark:text-amber-200 dark:ring-amber-800"
                    >
                      {copy.actionLabel}
                    </button>
                  )
                ) : null}
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
