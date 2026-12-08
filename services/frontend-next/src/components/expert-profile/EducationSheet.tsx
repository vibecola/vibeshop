"use client";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { FIELD } from "@/components/cabinet/sections";
import { Icon } from "@/components/icons";
import { DEGREES, type EducationRow } from "@/lib/expert-profile";

/**
 * Место учёбы на телефоне: заведение, уровень и год.
 *
 * Уровень нарисован списком, а не `<select>`: вариантов шесть, все видно
 * сразу, и «Среднее профессиональное» в родном списке iOS обрезается ровно
 * там, где начинается разница с «Средним». Тот же вывод, что у привязки номера
 * в профиле компании.
 *
 * Правки уходят в форму сразу, своей кнопки «Сохранить» здесь нет: формой
 * распоряжается полоса внизу страницы, и вторая кнопка обещала бы, что запись
 * уже уехала на сервер. Поэтому же удаление не переспрашивает: оно правит
 * состояние формы, и «Отмена» в полосе его вернёт.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  row: EducationRow | null;
  onChange: (patch: Partial<EducationRow>) => void;
  onDelete: () => void;
};

export function EducationSheet({ open, onClose, row, onChange, onDelete }: Props) {
  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Место учёбы"
      subtitle="Клиенты увидят это на вашей странице"
      footer={
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => {
              onDelete();
              onClose();
            }}
            aria-label="Удалить место учёбы"
            className="flex size-12 shrink-0 items-center justify-center rounded-xl border border-gray-200 bg-white text-red-500 transition-transform duration-fast ease-out active:scale-95 md:hover:bg-red-50"
          >
            <Icon name="delete" className="text-xl" />
          </button>
          <button
            type="button"
            onClick={onClose}
            className="h-12 flex-1 rounded-xl bg-primary text-[15px] font-bold text-white transition-[scale,background-color] duration-fast ease-out active:scale-[0.98] md:hover:bg-blue-600"
          >
            Готово
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        <div>
          <label
            htmlFor="education-institution"
            className="mb-1.5 block text-[13px] font-bold text-gray-700"
          >
            Учебное заведение <span className="text-red-500">*</span>
          </label>
          <input
            id="education-institution"
            type="text"
            maxLength={255}
            value={row?.institution ?? ""}
            placeholder="Например: МАРХИ"
            onChange={(event) => onChange({ institution: event.target.value })}
            className={FIELD}
          />
        </div>

        <div>
          <span className="mb-1.5 block text-[13px] font-bold text-gray-700">Уровень</span>
          <div className="flex flex-col gap-2">
            {DEGREES.map((degree) => {
              const active = row?.degree === degree.value;
              return (
                <button
                  key={degree.value}
                  type="button"
                  aria-pressed={active}
                  // Повторное нажатие снимает выбор: уровень необязателен, а
                  // без этого поставленную по ошибке отметку нечем убрать.
                  onClick={() => onChange({ degree: active ? "" : degree.value })}
                  className={`flex min-h-[52px] w-full items-center gap-2.5 rounded-xl border px-3 py-2 text-left transition-[scale,border-color,background-color] duration-fast ease-out active:scale-[0.985] ${
                    active
                      ? "border-primary bg-primary/[0.06]"
                      : "border-gray-200 bg-white md:hover:border-gray-300"
                  }`}
                >
                  <span
                    className={`min-w-0 flex-1 text-[15px] font-bold leading-tight ${
                      active ? "text-primary" : "text-neutral-text"
                    }`}
                  >
                    {degree.label}
                  </span>
                  {active ? <Icon name="check" className="shrink-0 text-xl text-primary" /> : null}
                </button>
              );
            })}
          </div>
        </div>

        <div>
          <label
            htmlFor="education-year"
            className="mb-1.5 block text-[13px] font-bold text-gray-700"
          >
            Год окончания
          </label>
          <input
            id="education-year"
            type="number"
            inputMode="numeric"
            min={1900}
            max={2100}
            value={row?.year ?? ""}
            placeholder="2018"
            onChange={(event) => onChange({ year: event.target.value })}
            className={`${FIELD} tabular-nums`}
          />
        </div>
      </div>
    </BottomSheet>
  );
}
