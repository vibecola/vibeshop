"use client";

import Link from "next/link";
import { periodLabel } from "@/lib/format";
import { SegmentedControl } from "./SegmentedControl";

/**
 * Шапка страницы внутри аналитики: возврат, заголовок объекта и период.
 *
 * Ссылка «назад» — обычный Link, а не history.back(): на страницу товара
 * заходят и по прямому адресу (из письма, из соседней вкладки), и кнопка,
 * которая в этом случае уводит с сайта, ведёт себя непредсказуемо.
 */

export const PERIODS = [
  { value: 7, label: "7 дней" },
  { value: 30, label: "30 дней" },
  { value: 90, label: "90 дней" },
] as const;

export function DetailHeader({
  backHref,
  backLabel,
  title,
  subtitle,
  days,
  onDays,
  badge,
}: {
  backHref: string;
  backLabel: string;
  title: string;
  subtitle?: string | null;
  days: number;
  onDays: (days: number) => void;
  /** Пометка рядом с заголовком — например, «не опубликован». */
  badge?: string | null;
}) {
  return (
    <header className="flex flex-col gap-4">
      <Link
        href={backHref}
        className="flex w-fit items-center gap-1 text-[13px] font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text"
      >
        <span className="material-symbols-outlined text-[18px]">
          chevron_left
        </span>
        {backLabel}
      </Link>

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-bold leading-tight tracking-tight text-neutral-text md:text-3xl">
              {title}
            </h1>
            {badge ? (
              <span className="rounded-full bg-[#fdeeee] px-2.5 py-1 text-xs font-bold text-[#c2410c]">
                {badge}
              </span>
            ) : null}
          </div>
          <p className="mt-1.5 text-[12.5px] text-neutral-text-secondary md:text-sm">
            {subtitle ? `${subtitle} · ` : ""}
            {periodLabel(days)} · дни по московскому времени
          </p>
        </div>
        {/* На телефоне переключатель и так переносится на свою строку —
            растянутый, он занимает её целиком, а не половину с пустотой
            справа, в которой глаз ищет ещё одну кнопку. */}
        <SegmentedControl
          ariaLabel="Период"
          options={PERIODS}
          value={days}
          onChange={onDays}
          stretch
        />
      </div>
    </header>
  );
}
