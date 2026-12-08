"use client";

import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import type { AttributeType } from "@/lib/portfolio-project";

/**
 * Характеристики проекта: набор полей, который специалист собирает сам.
 *
 * Справочник типов приходит с сервера, а выбор «какие показывать» — общая
 * шторка кабинета: на телефоне она выезжает снизу и утягивается пальцем, на
 * широком экране это тот же диалог посреди экрана. Своей рамки, своего
 * затемнения и своего Escape у этого выбора быть не должно: в этом же
 * редакторе рядом стоит `ProductsSheet` на той же поверхности, и две похожие
 * шторки, закрывающиеся по-разному, расходятся на первой же правке.
 *
 * Значения полей живут в родителе целиком, включая те, чей
 * флажок сняли: в оригинале снятие галочки стирало введённый текст навсегда,
 * так что вернуть поле означало набрать его заново. Здесь текст остаётся в
 * `values`, а на сервер уезжают только активные и непустые.
 *
 * Тип, которого нет в справочнике, всё равно рисуется: у проекта может быть
 * характеристика, чей тип позже убрали из общего списка, и молча спрятать
 * заполненное поле хуже, чем показать его без возможности добавить заново.
 */

type Props = {
  types: AttributeType[];
  activeIds: number[];
  values: Record<number, string>;
  onActiveChange: (ids: number[]) => void;
  onValueChange: (typeId: number, value: string) => void;
};

export function AttributesSection({
  types,
  activeIds,
  values,
  onActiveChange,
  onValueChange,
}: Props) {
  const [sheetOpen, setSheetOpen] = useState(false);
  const [draft, setDraft] = useState<number[]>(activeIds);

  useEffect(() => {
    if (sheetOpen) setDraft(activeIds);
  }, [sheetOpen, activeIds]);

  const byId = new Map(types.map((type) => [type.id, type]));
  const active = activeIds.map((id) => ({
    id,
    name: byId.get(id)?.name ?? `Характеристика ${id}`,
  }));

  return (
    <section className="rounded-xl border border-gray-100 bg-white p-5 shadow-sm md:p-8 dark:border-gray-700 dark:bg-[#1a2632]">
      <div className="mb-5 flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-neutral-text dark:text-white">
            <Icon name="list_alt" className="text-[22px] text-primary" />
            Характеристики проекта
          </h2>
          <p className="mt-1 text-xs text-gray-400">
            Добавьте параметры, важные для этого типа работы.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setSheetOpen(true)}
          className="flex items-center gap-2 self-start rounded-lg bg-primary/10 px-4 py-2 text-sm font-semibold text-primary transition-colors hover:bg-primary/20"
        >
          <Icon name="add_box" className="text-xl" />
          Добавить
        </button>
      </div>

      {active.length === 0 ? (
        <div className="rounded-xl border-2 border-dashed border-gray-200 bg-gray-50/50 px-4 py-8 text-center dark:border-gray-700 dark:bg-gray-800/30">
          <Icon
            name="list_alt"
            className="mb-1 text-[32px] text-gray-400 dark:text-gray-600"
          />
          <p className="text-sm font-medium text-gray-500 dark:text-gray-400">
            Характеристики не добавлены
          </p>
          <p className="mt-1 text-xs text-gray-400">
            Нажмите «Добавить», чтобы выбрать подходящие поля.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {active.map((attr) => (
            <div key={attr.id}>
              <div className="mb-1.5 flex items-end justify-between">
                <label
                  htmlFor={`attr-${attr.id}`}
                  className="text-sm font-semibold text-gray-700 dark:text-gray-300"
                >
                  {attr.name}
                </label>
                <button
                  type="button"
                  onClick={() => onActiveChange(activeIds.filter((id) => id !== attr.id))}
                  className="flex items-center gap-0.5 text-xs font-medium text-gray-400 transition-colors hover:text-red-500"
                >
                  <Icon name="close" className="text-sm" />
                  Убрать
                </button>
              </div>
              <input
                id={`attr-${attr.id}`}
                type="text"
                value={values[attr.id] ?? ""}
                onChange={(event) => onValueChange(attr.id, event.target.value)}
                placeholder={attr.name}
                className="block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 text-sm text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary dark:bg-gray-800 dark:text-white dark:focus:bg-gray-900"
              />
            </div>
          ))}
        </div>
      )}

      <BottomSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        title="Выберите характеристики"
        subtitle="Отметьте характеристики для отображения в проекте"
        footer={
          <div className="flex items-center justify-end gap-3">
            <button
              type="button"
              onClick={() => setSheetOpen(false)}
              className="flex h-11 items-center rounded-lg px-5 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-100"
            >
              Отмена
            </button>
            <button
              type="button"
              onClick={() => {
                // Порядок сохраняем прежний, новые дописываем в конец: иначе
                // уже заполненные поля прыгали бы по сетке после каждого
                // «Применить».
                const kept = activeIds.filter((id) => draft.includes(id));
                const added = draft.filter((id) => !activeIds.includes(id));
                onActiveChange([...kept, ...added]);
                setSheetOpen(false);
              }}
              className="flex h-11 items-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-all hover:bg-primary-dark active:scale-95"
            >
              <Icon name="check" className="text-lg" />
              Применить
            </button>
          </div>
        }
      >
        {types.length === 0 ? (
          <p className="py-4 text-center text-sm text-gray-400">
            Типы характеристик не загружены
          </p>
        ) : (
          <div className="space-y-2">
            {types.map((type) => {
              const checked = draft.includes(type.id);
              return (
                <label
                  key={type.id}
                  className={`flex cursor-pointer items-center gap-3 rounded-lg border p-3 transition-colors ${
                    checked
                      ? "border-primary bg-primary/5"
                      : "border-gray-200 hover:bg-gray-50"
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() =>
                      setDraft((prev) =>
                        prev.includes(type.id)
                          ? prev.filter((id) => id !== type.id)
                          : [...prev, type.id],
                      )
                    }
                    className="size-5 rounded border-gray-300 text-primary focus:ring-primary"
                  />
                  <span className="text-sm font-medium text-gray-900">{type.name}</span>
                </label>
              );
            })}
          </div>
        )}
      </BottomSheet>
    </section>
  );
}
