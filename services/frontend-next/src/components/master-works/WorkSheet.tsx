"use client";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { FIELD } from "@/components/cabinet/sections";
import { Icon } from "@/components/icons";
import {
  onlyDigits,
  rowError,
  rub,
  typicalLabel,
  type UnitOption,
  type WorkRow,
} from "@/lib/master-works";

/**
 * Цена одной работы на телефоне.
 *
 * Строка прайса на телефоне — название и цена, а два поля ввода под каждой
 * превращали двадцать работ в четыре экрана прокрутки. Поля уезжают в шторку,
 * как у места учёбы в профиле; на широком экране они стоят в строке таблицы.
 *
 * Своей кнопки «Сохранить» нет: шторка правит форму, а формой распоряжается
 * полоса внизу страницы. Поэтому же удаление не переспрашивает — «Отмена» в
 * полосе его вернёт.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  row: WorkRow | null;
  unitLabel: string;
  units: UnitOption[];
  onChange: (changes: Partial<WorkRow>) => void;
  onDelete: () => void;
};

export function WorkSheet({ open, onClose, row, unitLabel, units, onChange, onDelete }: Props) {
  const error = row ? rowError(row) : null;
  const typical = row ? typicalLabel(row.typicalFrom, row.typicalTo) : "";
  // Единицу выбирают только у новой своей формулировки: у работы словаря она
  // своя, а у сохранённой — уже записана в словарь вместе со строкой.
  const unitEditable = !!row && row.workId === null;

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={row?.name ?? "Работа"}
      subtitle={unitEditable ? "Ваша формулировка" : unitLabel}
      footer={
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => {
              onDelete();
              onClose();
            }}
            aria-label="Убрать работу из прайса"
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
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label htmlFor="work-price-from" className="mb-1.5 block text-[13px] font-bold text-gray-700">
              Цена от, ₽
            </label>
            <input
              id="work-price-from"
              type="text"
              inputMode="numeric"
              value={row?.from ?? ""}
              placeholder={row?.typicalFrom ? rub(row.typicalFrom) : "0"}
              onChange={(event) => onChange({ from: onlyDigits(event.target.value) })}
              className={`${FIELD} tabular-nums`}
            />
          </div>
          <div>
            <label htmlFor="work-price-to" className="mb-1.5 block text-[13px] font-bold text-gray-700">
              До, ₽ <span className="font-normal text-gray-400">необязательно</span>
            </label>
            <input
              id="work-price-to"
              type="text"
              inputMode="numeric"
              value={row?.to ?? ""}
              placeholder={row?.typicalTo ? rub(row.typicalTo) : ""}
              onChange={(event) => onChange({ to: onlyDigits(event.target.value) })}
              className={`${FIELD} tabular-nums`}
            />
          </div>
        </div>

        {error ? (
          <p className="flex items-start gap-1.5 text-[13px] leading-snug text-red-500">
            <Icon name="error" className="mt-px shrink-0 text-base" />
            {error}
          </p>
        ) : (
          <p className="text-[13px] leading-snug text-neutral-text-secondary">
            {typical ? `Другие мастера: ${typical}. ` : ""}
            Цена — ориентир, точную вы назовёте после осмотра. Без цены клиент увидит «цена по
            запросу».
          </p>
        )}

        {unitEditable ? (
          <div>
            <span className="mb-1.5 block text-[13px] font-bold text-gray-700">За что цена</span>
            <div className="flex flex-wrap gap-2">
              {units.map((unit) => {
                const active = row?.unit === unit.value;
                return (
                  <button
                    key={unit.value}
                    type="button"
                    aria-pressed={active}
                    onClick={() => onChange({ unit: unit.value })}
                    className={`h-11 rounded-full border px-3.5 text-[13px] font-bold transition-[scale,border-color,background-color] duration-fast ease-out active:scale-95 ${
                      active
                        ? "border-primary bg-primary/[0.06] text-primary"
                        : "border-gray-200 bg-white text-neutral-text"
                    }`}
                  >
                    {unit.label}
                  </button>
                );
              })}
            </div>
          </div>
        ) : null}
      </div>
    </BottomSheet>
  );
}
