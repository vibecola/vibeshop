"use client";

import { DAY_NAMES } from "@/lib/company-profile";

import { FIELD, Section, SectionBody, SectionHead } from "@/components/cabinet/sections";

/**
 * Время работы: рабочие дни и часы. Один график на всю компанию.
 *
 * Отделено от контактов в свою карточку. В шаблоне это была одна секция с
 * полосой посередине, и на телефоне полоса во всю ширину карточки читалась не
 * как «дальше про другое», а как две карточки, слипшиеся по ошибке: карточка
 * там и есть группировка.
 */

const DAY_PRESETS: { key: string; label: string; days: number[] }[] = [
  { key: "weekdays", label: "Пн-Пт", days: [0, 1, 2, 3, 4] },
  { key: "weekdays-sat", label: "Пн-Сб", days: [0, 1, 2, 3, 4, 5] },
  { key: "everyday", label: "Ежедневно", days: [0, 1, 2, 3, 4, 5, 6] },
];

type Props = {
  workDays: number[];
  onWorkDaysChange: (days: number[]) => void;
  workFrom: string;
  workTo: string;
  onWorkHoursChange: (from: string, to: string) => void;
  /** Ошибка «конец раньше начала»: считает её владелец формы, показываем здесь. */
  workHoursInvalid: boolean;
};

export function HoursSection({
  workDays,
  onWorkDaysChange,
  workFrom,
  workTo,
  onWorkHoursChange,
  workHoursInvalid,
}: Props) {
  const current = [...workDays].sort((a, b) => a - b).join(",");
  const hasHours = !!workFrom || !!workTo;

  return (
    <Section>
      <SectionHead
        icon="schedule"
        tone="amber"
        title="Время работы"
        sub="Один график на все точки продаж."
      />
      <SectionBody className="flex flex-col gap-5">
        <div>
          <div className="mb-2 flex items-center justify-between gap-3 md:max-w-md">
            <span className="text-[13px] font-bold text-gray-700">Рабочие дни</span>
            {workDays.length ? (
              <button
                type="button"
                onClick={() => onWorkDaysChange([])}
                className="text-[13px] font-bold text-gray-400 transition-colors md:hover:text-gray-600"
              >
                Сбросить
              </button>
            ) : null}
          </div>

          {/* Наборы дней — тремя равными кнопками, а не текстовыми ссылками в
              углу: ссылка в 13 пикселей рядом с заголовком на телефоне не
              нажимается, а этими днями задают график почти всегда. */}
          <div className="mb-2 flex gap-1.5 md:max-w-md">
            {DAY_PRESETS.map((preset) => {
              const active = current === preset.days.join(",");
              return (
                <button
                  key={preset.key}
                  type="button"
                  aria-pressed={active}
                  onClick={() => onWorkDaysChange(preset.days)}
                  className={`h-11 min-w-0 flex-1 rounded-[10px] border px-1.5 text-[13px] font-bold transition-[scale,background-color] duration-fast ease-out active:scale-95 ${
                    active
                      ? "border-primary/25 bg-primary/10 text-primary"
                      : "border-gray-200 bg-white text-neutral-text-secondary md:hover:border-gray-300"
                  }`}
                >
                  {preset.label}
                </button>
              );
            })}
          </div>

          {/* Семь колонок сеткой, а не переносом: перенос на 320px оставлял
              «Вс» одно во второй строке, и неделя переставала читаться неделей. */}
          <div className="grid grid-cols-7 gap-1.5 md:max-w-md">
            {DAY_NAMES.map((day, index) => {
              const active = workDays.includes(index);
              return (
                <button
                  key={day}
                  type="button"
                  aria-pressed={active}
                  aria-label={day}
                  onClick={() =>
                    onWorkDaysChange(
                      active
                        ? workDays.filter((value) => value !== index)
                        : [...workDays, index].sort((a, b) => a - b),
                    )
                  }
                  className={`flex h-11 items-center justify-center rounded-[11px] text-sm font-bold transition-[scale,background-color] duration-fast ease-out active:scale-95 ${
                    active
                      ? "bg-primary text-white shadow-sm"
                      : "bg-[#f0f2f4] text-neutral-text-secondary md:hover:bg-primary/10 md:hover:text-primary"
                  }`}
                >
                  {day}
                </button>
              );
            })}
          </div>
        </div>

        <div>
          {/* Сброс часов стоит в строке подписи, а не квадратной кнопкой рядом
              с полями: на 320px эта кнопка отбирала у двух полей 52 пикселя, и
              родное поле времени показывало «09:» вместо «09:00». */}
          <div className="mb-2 flex items-center justify-between gap-3 md:max-w-md">
            <span className="text-[13px] font-bold text-gray-700">Рабочие часы</span>
            {hasHours ? (
              <button
                type="button"
                onClick={() => onWorkHoursChange("", "")}
                className="text-[13px] font-bold text-gray-400 transition-colors md:hover:text-gray-600"
              >
                Сбросить
              </button>
            ) : null}
          </div>
          <div className="flex items-center gap-2 md:max-w-md">
            <input
              type="time"
              value={workFrom}
              aria-label="Начало рабочего дня"
              onChange={(event) => onWorkHoursChange(event.target.value, workTo)}
              className={`${FIELD} min-w-0 flex-1 px-2 text-center font-bold tabular-nums md:max-w-[160px] md:px-3`}
            />
            <span className="shrink-0 font-bold text-gray-400">–</span>
            <input
              type="time"
              value={workTo}
              aria-label="Конец рабочего дня"
              onChange={(event) => onWorkHoursChange(workFrom, event.target.value)}
              className={`${FIELD} min-w-0 flex-1 px-2 text-center font-bold tabular-nums md:max-w-[160px] md:px-3`}
            />
          </div>
          {workHoursInvalid ? (
            <p className="mt-1.5 text-xs text-red-500">
              Время окончания должно быть позже времени начала
            </p>
          ) : null}
        </div>
      </SectionBody>
    </Section>
  );
}
