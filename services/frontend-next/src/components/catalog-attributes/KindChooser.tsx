"use client";

import { useState } from "react";

import { Icon } from "@/components/icons";
import { ATTRIBUTE_UNIT_MAX } from "@/lib/admin-attributes";
import {
  isSpecKind,
  KIND_HINTS,
  KIND_LABELS,
  SPEC_KINDS,
  type AttributeKind,
  type ColorPaletteEntry,
  type KindChoice,
} from "@/lib/catalog-attributes";
import {
  normalizeHex,
  readyColorValues,
  type ColorValueDraft,
} from "@/lib/catalog-attributes-logic";

/**
 * Выбор типа характеристики: три кнопки, единица у числа, значения у цвета.
 *
 * Один на три места — создание новой, характеристику поставщика без годного
 * типа и смену типа в строке набора. Три копии кнопок разошлись бы в подписях
 * и в правиле «единица только у числа» на первой же правке.
 *
 * Единица — отдельным полем. Вписанная в имя, она и развела «Ширину» и
 * «Ширину, мм» в два объекта.
 *
 * **У цвета значения вписывают здесь же.** Остальные типы этого не просят:
 * числа нейронка возьмёт из карточки, строки подберёт по описанию, а hex
 * придумать не может — его знает человек. Базовый цвет выбирается из общего
 * справочника: без него сервер отвечает 400, и он же даёт hex по умолчанию,
 * чтобы образец не набирали вслепую.
 *
 * Недописанная строка не отправляется (`readyColorValues`), и экран говорит об
 * этом до нажатия, а не после отказа сервера.
 */

type Props = {
  initialKind?: AttributeKind;
  initialUnit?: string | null;
  submitLabel: string;
  busy: boolean;
  /** Базовые цвета: общий справочник, один на весь каталог. */
  palette: ColorPaletteEntry[];
  /** Новый базовый цвет. `null` — сервер отказал, строка остаётся открытой. */
  onCreatePaletteColor: (input: { name: string; hex: string }) => Promise<ColorPaletteEntry | null>;
  onSubmit: (choice: KindChoice) => void;
  onCancel: () => void;
};

let rowCounter = 0;
function newRow(): ColorValueDraft {
  return { key: `color-${++rowCounter}`, name: "", hex: "", baseColorId: null };
}

export function KindChooser({
  initialKind,
  initialUnit,
  submitLabel,
  busy,
  palette,
  onCreatePaletteColor,
  onSubmit,
  onCancel,
}: Props) {
  const [kind, setKind] = useState<AttributeKind | null>(
    initialKind && isSpecKind(initialKind) ? initialKind : null,
  );
  const [unit, setUnit] = useState(initialUnit ?? "");
  const [values, setValues] = useState<ColorValueDraft[]>([]);
  /** Строка, у которой открыт выбор базового цвета. */
  const [pickerKey, setPickerKey] = useState<string | null>(null);
  const [newColor, setNewColor] = useState<{ name: string; hex: string } | null>(null);
  const [addingColor, setAddingColor] = useState(false);

  const ready = readyColorValues(values);
  const incomplete = kind === "color" && values.length > ready.length;

  const submit = () => {
    if (!kind) return;
    onSubmit({
      kind,
      unit: kind === "number" ? unit.trim() || null : null,
      values: kind === "color" ? ready : undefined,
    });
  };

  const patchRow = (key: string, patch: Partial<ColorValueDraft>) => {
    setValues((prev) => prev.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  };

  const pickBase = (row: ColorValueDraft, color: ColorPaletteEntry) => {
    // Hex подставляется из базового цвета, пока человек не вписал свой: иначе
    // правка базового цвета затирала бы набранный вручную образец.
    const own = normalizeHex(row.hex);
    const keepOwn =
      own !== null && own !== normalizeHex(baseHexOf(row.baseColorId, palette) ?? "");
    patchRow(row.key, {
      baseColorId: color.id,
      hex: keepOwn ? row.hex : color.hex_code,
    });
    setPickerKey(null);
  };

  const addColor = async () => {
    if (!newColor) return;
    const name = newColor.name.trim();
    const hex = normalizeHex(newColor.hex);
    if (!name || !hex) return;
    setAddingColor(true);
    const created = await onCreatePaletteColor({ name, hex });
    setAddingColor(false);
    if (!created) return;
    setNewColor(null);
    const row = values.find((value) => value.key === pickerKey);
    if (row) pickBase(row, created);
  };

  return (
    <div className="flex flex-col gap-3 rounded-lg bg-neutral-50 p-3">
      <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Тип характеристики">
        {SPEC_KINDS.map((value) => (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={kind === value}
            onClick={() => setKind(value)}
            className={`rounded-lg px-2.5 py-1.5 text-sm font-medium transition-colors ${
              kind === value
                ? "bg-primary text-white"
                : "bg-white text-neutral-text hover:bg-neutral-100"
            }`}
          >
            {KIND_LABELS[value]}
          </button>
        ))}
      </div>

      <p className="text-xs text-neutral-text-secondary">
        {kind ? KIND_HINTS[kind] : "Выберите, как приложение покажет эту характеристику."}
      </p>

      {kind === "number" ? (
        <input
          type="text"
          value={unit}
          maxLength={ATTRIBUTE_UNIT_MAX}
          onChange={(event) => setUnit(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              submit();
            }
          }}
          placeholder="Единица измерения: мм, Вт, К"
          aria-label="Единица измерения"
          className="rounded-lg border border-neutral-200 bg-white px-2.5 py-1.5 text-sm outline-none transition-all focus:border-primary focus:ring-2 focus:ring-primary"
        />
      ) : null}

      {kind === "color" ? (
        <div className="flex flex-col gap-2">
          <p className="text-xs text-neutral-text-secondary">
            Впишите цвета, которые бывают у таких товаров. У каждого свой образец.
            Нейронка потом добавит найденное к этому списку.
          </p>

          <ul className="flex flex-col gap-2">
            {values.map((row) => {
              const baseHex = baseHexOf(row.baseColorId, palette);
              const ownHex = normalizeHex(row.hex);
              const swatch = ownHex ?? baseHex;

              return (
                <li key={row.key} className="flex flex-col gap-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="text"
                      value={row.name}
                      maxLength={255}
                      onChange={(event) => patchRow(row.key, { name: event.target.value })}
                      placeholder="Название: венге, дуб сонома"
                      aria-label="Название значения"
                      className="min-w-0 flex-1 rounded-lg border border-neutral-200 bg-white px-2.5 py-1.5 text-sm outline-none transition-all focus:border-primary focus:ring-2 focus:ring-primary"
                    />

                    <button
                      type="button"
                      onClick={() => setPickerKey(pickerKey === row.key ? null : row.key)}
                      aria-expanded={pickerKey === row.key}
                      className="flex shrink-0 items-center gap-1.5 rounded-lg border border-neutral-200 bg-white px-2 py-1.5 text-xs text-neutral-text-secondary transition-colors hover:bg-neutral-100"
                    >
                      <span
                        aria-hidden="true"
                        className="size-4 shrink-0 rounded-full border border-neutral-300"
                        style={swatch ? { backgroundColor: swatch } : undefined}
                      />
                      {baseColorName(row.baseColorId, palette) ?? "Базовый цвет"}
                    </button>

                    <input
                      type="text"
                      value={row.hex}
                      maxLength={7}
                      onChange={(event) => patchRow(row.key, { hex: event.target.value })}
                      placeholder="#3B2F2F"
                      aria-label="Свой hex"
                      className={`w-24 shrink-0 rounded-lg border bg-white px-2.5 py-1.5 font-mono text-sm outline-none transition-all focus:ring-2 focus:ring-primary ${
                        row.hex && !ownHex
                          ? "border-amber-500 focus:border-amber-500"
                          : "border-neutral-200 focus:border-primary"
                      }`}
                    />

                    <button
                      type="button"
                      onClick={() =>
                        setValues((prev) => prev.filter((value) => value.key !== row.key))
                      }
                      aria-label={`Убрать значение «${row.name || "без названия"}»`}
                      className="shrink-0 rounded-lg p-1 text-neutral-400 transition-colors hover:bg-neutral-100 hover:text-red-600"
                    >
                      <Icon name="close" style={{ fontSize: 16 }} />
                    </button>
                  </div>

                  {pickerKey === row.key ? (
                    <div className="flex flex-col gap-2 rounded-lg border border-neutral-200 bg-white p-2">
                      <div className="flex flex-wrap gap-1.5">
                        {palette.map((color) => (
                          <button
                            key={color.id}
                            type="button"
                            onClick={() => pickBase(row, color)}
                            title={`${color.name} · ${color.hex_code}`}
                            aria-label={color.name}
                            className={`size-7 rounded-full border transition-transform hover:scale-110 ${
                              row.baseColorId === color.id
                                ? "border-primary ring-2 ring-primary"
                                : "border-neutral-300"
                            }`}
                            style={{ backgroundColor: color.hex_code }}
                          />
                        ))}
                      </div>

                      {newColor ? (
                        <div className="flex flex-wrap items-center gap-2">
                          <input
                            type="text"
                            value={newColor.name}
                            maxLength={50}
                            onChange={(event) =>
                              setNewColor({ ...newColor, name: event.target.value })
                            }
                            placeholder="Название базового цвета"
                            aria-label="Название базового цвета"
                            className="min-w-0 flex-1 rounded-lg border border-neutral-200 px-2.5 py-1.5 text-sm outline-none focus:border-primary focus:ring-2 focus:ring-primary"
                          />
                          <input
                            type="text"
                            value={newColor.hex}
                            maxLength={7}
                            onChange={(event) =>
                              setNewColor({ ...newColor, hex: event.target.value })
                            }
                            placeholder="#8B5A2B"
                            aria-label="Hex базового цвета"
                            className="w-24 shrink-0 rounded-lg border border-neutral-200 px-2.5 py-1.5 font-mono text-sm outline-none focus:border-primary focus:ring-2 focus:ring-primary"
                          />
                          <button
                            type="button"
                            disabled={
                              addingColor ||
                              !newColor.name.trim() ||
                              normalizeHex(newColor.hex) === null
                            }
                            onClick={() => void addColor()}
                            className="shrink-0 rounded-lg bg-primary px-3 py-1.5 text-sm font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
                          >
                            Добавить
                          </button>
                          <button
                            type="button"
                            onClick={() => setNewColor(null)}
                            className="shrink-0 rounded-lg px-2 py-1.5 text-sm font-medium text-neutral-text-secondary hover:bg-neutral-100"
                          >
                            Отмена
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setNewColor({ name: "", hex: "" })}
                          className="flex items-center gap-1.5 self-start rounded-lg px-2 py-1 text-sm font-medium text-primary transition-colors hover:bg-primary/5"
                        >
                          <Icon name="add" style={{ fontSize: 16 }} />
                          Нового цвета нет в списке
                        </button>
                      )}
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>

          <button
            type="button"
            onClick={() => setValues((prev) => [...prev, newRow()])}
            className="flex items-center gap-1.5 self-start rounded-lg px-2 py-1 text-sm font-medium text-primary transition-colors hover:bg-primary/5"
          >
            <Icon name="add" style={{ fontSize: 16 }} />
            Добавить цвет
          </button>

          {incomplete ? (
            <p className="text-xs text-amber-700">
              Строки без названия, без базового цвета или с непонятным hex не сохранятся.
            </p>
          ) : null}
        </div>
      ) : null}

      <div className="flex gap-2">
        <button
          type="button"
          disabled={busy || !kind}
          onClick={submit}
          className="rounded-lg bg-primary px-3 py-1.5 text-sm font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
        >
          {submitLabel}
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg px-3 py-1.5 text-sm font-medium text-neutral-text-secondary hover:bg-neutral-100"
        >
          Отмена
        </button>
      </div>
    </div>
  );
}

function baseColorOf(
  baseColorId: number | null,
  palette: ColorPaletteEntry[],
): ColorPaletteEntry | undefined {
  return baseColorId === null ? undefined : palette.find((color) => color.id === baseColorId);
}

function baseHexOf(baseColorId: number | null, palette: ColorPaletteEntry[]): string | null {
  return baseColorOf(baseColorId, palette)?.hex_code ?? null;
}

function baseColorName(baseColorId: number | null, palette: ColorPaletteEntry[]): string | null {
  return baseColorOf(baseColorId, palette)?.name ?? null;
}
