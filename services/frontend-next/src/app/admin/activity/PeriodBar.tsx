"use client";

import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { DateField as CalendarField } from "@/components/ui/DateField";
import { PERIODS, type PeriodKey } from "@/lib/activity-period";

import type { SetFilters } from "./filters";

/**
 * Период отбора. «Период» раскрывает две даты; у готовых вариантов дат в
 * адресе нет, они считаются от сегодняшнего дня по Москве при каждом запросе,
 * и ссылка «за 7 дней» завтра покажет завтрашние семь дней.
 */
export function PeriodBar({
  period,
  from,
  to,
  onFilters,
  dates = true,
}: {
  period: PeriodKey;
  from: string | null;
  to: string | null;
  onFilters: SetFilters;
  /**
   * Рисовать ли даты своего периода рядом. На телефоне переключатель стоит
   * снаружи, а даты лежат в шторке фильтров (`PeriodDates`): две строки по
   * 40px под переключателем отодвигали бы ленту ещё ниже.
   */
  dates?: boolean;
}) {
  return (
    <>
      <SegmentedControl
        options={PERIODS}
        value={period}
        onChange={(value) =>
          onFilters(
            value === "custom" ? { period: value } : { period: value, from: null, to: null },
          )
        }
        ariaLabel="Период"
        // На телефоне четыре варианта шире колонки: растянутый переключатель
        // переносит их внутри себя, а не за край экрана.
        stretch
      />
      {dates && period === "custom" ? <PeriodDates from={from} to={to} onFilters={onFilters} /> : null}
    </>
  );
}

/**
 * Две даты своего периода. Ввод даты сам ставит `period=custom`: в шторке
 * фильтров поля стоят всегда, и заполнить дату при выбранных «7 дней» должно
 * означать «свой период», а не молча пропасть.
 */
export function PeriodDates({
  from,
  to,
  onFilters,
}: {
  from: string | null;
  to: string | null;
  onFilters: SetFilters;
}) {
  return (
    <>
      <DateField
        label="с"
        value={from}
        range={{ to }}
        onChange={(value) => onFilters({ period: "custom", from: value })}
      />
      <DateField
        label="по"
        value={to}
        range={{ from }}
        onChange={(value) => onFilters({ period: "custom", to: value })}
      />
    </>
  );
}

function DateField({
  label,
  value,
  range,
  onChange,
}: {
  label: string;
  value: string | null;
  range: { from?: string | null; to?: string | null };
  onChange: (value: string | null) => void;
}) {
  return (
    <CalendarField
      tone="compact"
      label={label}
      value={value ?? ""}
      range={range}
      clearable
      placeholder="дата"
      onChange={(next) => onChange(next || null)}
      ariaLabel={label === "с" ? "Начало периода" : "Конец периода"}
      className="h-10 font-bold shadow-sm"
      wrapperClassName="w-full sm:w-48"
    />
  );
}
