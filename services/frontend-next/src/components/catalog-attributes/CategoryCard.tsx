"use client";

import { useState } from "react";

import { Icon } from "@/components/icons";
import { num, plural, pluralWord } from "@/lib/format";
import {
  isSpecKind,
  kindLabel,
  type CatalogCategoryNode,
  type CategoryAttributeNode,
  type CategoryIndex,
  type ColorPaletteEntry,
  type DictionaryAttribute,
  type KindChoice,
} from "@/lib/catalog-attributes";
import { ancestorsOf, categorySummary, filledIn, inheritedFor } from "@/lib/catalog-attributes-logic";

import { AttributePicker } from "./AttributePicker";
import { KindChooser } from "./KindChooser";
import { ValueDictionarySheet } from "./ValueDictionary";

/**
 * Карточка выбранной категории: что нужно знать о товаре для хорошего поиска.
 *
 * Список один. Полученное от группы стоит в нём же, с пометкой «из „Мебели“»,
 * и убирается там, где задано: пометка ведёт туда.
 *
 * Имя и тип строки берутся из справочника, а не из черновика набора: тип —
 * свойство характеристики на весь каталог, и после его смены черновик держал
 * бы старую подпись.
 */

type Props = {
  node: CatalogCategoryNode;
  index: CategoryIndex;
  /** Набор в правке. Отличие от `node.attributes` и есть «несохранено». */
  draft: CategoryAttributeNode[];
  dictionary: DictionaryAttribute[];
  dictionaryById: Map<number, DictionaryAttribute>;
  usage: Map<number, number>;
  dirty: boolean;
  saving: boolean;
  onChange: (next: CategoryAttributeNode[]) => void;
  onSave: () => void;
  onReset: () => void;
  onGoTo: (categoryId: number) => void;
  onPick: (attribute: DictionaryAttribute) => void;
  onAdopt: (attribute: DictionaryAttribute, choice: KindChoice) => void;
  onCreate: (input: { name: string } & KindChoice) => void;
  /** `true` — тип сменён; `false` — человек передумал или сервер отказал. */
  onChangeType: (attribute: DictionaryAttribute, choice: KindChoice) => Promise<boolean>;
  /** Базовые цвета для выбора типа «Цвет». */
  palette: ColorPaletteEntry[];
  onCreatePaletteColor: (input: { name: string; hex: string }) => Promise<ColorPaletteEntry | null>;
  /** Решение в словаре значений поменяло счётчики — перечитать дерево. */
  onValuesChanged: () => void;
};

type Row = {
  attributeId: number;
  name: string;
  info: DictionaryAttribute | undefined;
  kind: CategoryAttributeNode["kind"];
  unit: string | null;
  from: { id: number; name: string } | null;
  /** Счётчики значений — с узла, где характеристика задана. */
  canonical: number;
  pending: number;
};

export function CategoryCard({
  node,
  index,
  draft,
  dictionary,
  dictionaryById,
  usage,
  dirty,
  saving,
  onChange,
  onSave,
  onReset,
  onGoTo,
  onPick,
  onAdopt,
  onCreate,
  onChangeType,
  palette,
  onCreatePaletteColor,
  onValuesChanged,
}: Props) {
  const [editingId, setEditingId] = useState<number | null>(null);
  // Открытый словарь значений. Отдельно от смены типа: смотреть значения и
  // менять тип — разные дела, и одно не должно закрывать другое.
  const [valuesId, setValuesId] = useState<number | null>(null);

  const path = ancestorsOf(node, index).reverse();
  const inherited = inheritedFor(node, index);

  const toRow = (
    attribute: CategoryAttributeNode,
    from: { id: number; name: string } | null,
  ): Row => {
    const info = dictionaryById.get(attribute.attribute_id);
    return {
      attributeId: attribute.attribute_id,
      name: info?.name ?? attribute.name,
      info,
      kind: info?.kind ?? attribute.kind,
      unit: info ? info.unit : attribute.unit,
      from,
      canonical: attribute.values_canonical,
      pending: attribute.values_pending ?? 0,
    };
  };

  const rows: Row[] = [
    ...inherited.map((i) => toRow(i.attribute, { id: i.fromId, name: i.fromName })),
    ...draft.map((a) => toRow(a, null)),
  ];
  const taken = new Set(rows.map((r) => r.attributeId));
  const opened = rows.find((r) => r.attributeId === valuesId) ?? null;

  const remove = (attributeId: number) => {
    onChange(draft.filter((a) => a.attribute_id !== attributeId));
    if (editingId === attributeId) setEditingId(null);
    if (valuesId === attributeId) setValuesId(null);
  };

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-col gap-2">
        {path.length > 0 ? (
          <p className="flex flex-wrap items-center gap-1 text-xs text-neutral-text-secondary">
            {path.map((ancestor) => (
              <span key={ancestor.id} className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => onGoTo(ancestor.id)}
                  className="hover:text-primary hover:underline"
                >
                  {ancestor.name}
                </button>
                <Icon name="chevron_right" style={{ fontSize: 14 }} />
              </span>
            ))}
          </p>
        ) : null}

        <h2 className="text-xl font-bold text-neutral-text">{node.name}</h2>

        <p className="text-sm text-neutral-text-secondary">
          {node.is_leaf
            ? `Нейронка будет искать эти характеристики у товаров категории. Товаров сейчас: ${num(node.product_count)}.`
            : "Это группа. Её характеристики получат все категории внутри."}
        </p>

        {!node.is_leaf && node.product_count > 0 ? (
          <p className="flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
            <Icon name="warning" className="mt-0.5 shrink-0" style={{ fontSize: 16 }} />
            <span>
              В самой группе: {plural(node.product_count, "товар", "товара", "товаров")}. Нейронка спрашивает
              характеристики с категорий внутри, поэтому эти товары она пропустит.
            </span>
          </p>
        ) : null}
      </header>

      {node.is_leaf && rows.length > 0 ? <SummaryTiles node={node} index={index} /> : null}

      <section className="flex flex-col gap-2">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <h3 className="text-sm font-semibold text-neutral-text">Что нужно знать о товаре</h3>
          {rows.length > 0 ? (
            <span className="text-xs text-neutral-text-secondary">Порядок — порядок фильтров в приложении</span>
          ) : null}
        </div>

        {rows.length === 0 ? (
          <p className="rounded-lg bg-neutral-50 px-3 py-3 text-sm text-neutral-text-secondary">
            Здесь пока ничего не задано. Добавьте то, без чего товар этой категории плохо
            ищется.
          </p>
        ) : (
          <ul className="flex flex-col divide-y divide-neutral-200 overflow-hidden rounded-xl border border-neutral-200">
            {rows.map((row) => {
              const editing = editingId === row.attributeId;
              const typed = isSpecKind(row.kind);

              return (
                <li key={row.attributeId}>
                  <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 px-3 py-3 md:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1.1fr)_auto]">
                    <div className="flex min-w-0 flex-col items-start gap-1">
                      <span className="max-w-full truncate text-neutral-text">{row.name}</span>
                      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <button
                          type="button"
                          disabled={!row.info || saving}
                          onClick={() => setEditingId(editing ? null : row.attributeId)}
                          aria-expanded={editing}
                          title="Сменить тип"
                          className={`rounded-full px-2 py-0.5 text-xs font-medium transition-colors disabled:opacity-50 ${
                            typed
                              ? "bg-neutral-100 text-neutral-text-secondary hover:bg-neutral-200"
                              : "bg-amber-100 text-amber-800 hover:bg-amber-200"
                          }`}
                        >
                          {typed ? kindLabel(row.kind, row.unit) : "Выберите тип"}
                        </button>
                        {row.from ? (
                          <button
                            type="button"
                            onClick={() => row.from && onGoTo(row.from.id)}
                            className="text-xs font-medium text-primary hover:underline"
                          >
                            из «{row.from.name}»
                          </button>
                        ) : null}
                      </span>
                    </div>

                    <div className="col-span-2 row-start-2 md:col-span-1 md:row-start-auto">
                      <FillCell node={node} attributeId={row.attributeId} />
                    </div>

                    <div className="col-span-2 row-start-3 md:col-span-1 md:row-start-auto">
                      {row.kind === "number" ? (
                        // У числа канон — единица, а не список: словарь значений ему не нужен.
                        <span className="text-sm text-neutral-text-secondary">Диапазон «от — до»</span>
                      ) : (
                        <ValuesButton row={row} onOpen={() => setValuesId(row.attributeId)} />
                      )}
                    </div>

                    <div className="col-start-2 row-start-1 md:col-start-auto md:row-start-auto">
                      {row.from ? (
                        // Полученное от группы убирается там, где задано: ссылка «из …» ведёт туда.
                        <span className="block size-7" aria-hidden="true" />
                      ) : (
                        <button
                          type="button"
                          onClick={() => remove(row.attributeId)}
                          aria-label={`Убрать «${row.name}»`}
                          className="rounded-lg p-1 text-neutral-400 transition-colors hover:bg-neutral-100 hover:text-red-600"
                        >
                          <Icon name="close" style={{ fontSize: 18 }} />
                        </button>
                      )}
                    </div>
                  </div>

                  {editing && row.info ? (
                    <div className="border-t border-neutral-200 p-3">
                      <KindChooser
                        initialKind={row.kind}
                        initialUnit={row.unit}
                        submitLabel="Сменить тип"
                        busy={saving}
                        palette={palette}
                        onCreatePaletteColor={onCreatePaletteColor}
                        onSubmit={(choice) => {
                          const info = row.info;
                          if (!info) return;
                          void onChangeType(info, choice).then((ok) => {
                            if (ok) setEditingId(null);
                          });
                        }}
                        onCancel={() => setEditingId(null)}
                      />
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}

        <AttributePicker
          dictionary={dictionary}
          usage={usage}
          takenIds={taken}
          busy={saving}
          onPick={onPick}
          onAdopt={onAdopt}
          onCreate={onCreate}
          palette={palette}
          onCreatePaletteColor={onCreatePaletteColor}
        />
      </section>

      <ValueDictionarySheet
        open={opened !== null}
        onClose={() => setValuesId(null)}
        attributeId={opened?.attributeId ?? null}
        name={opened?.name ?? ""}
        kind={opened?.kind ?? "enum"}
        categoryId={node.id}
        categoryName={node.name}
        onDecided={onValuesChanged}
      />

      {dirty ? (
        <div className="sticky bottom-0 flex flex-wrap items-center gap-3 border-t border-neutral-200 bg-white/95 px-1 py-3 backdrop-blur">
          <span className="flex-1 text-sm text-neutral-text-secondary">
            Есть несохранённые изменения.
          </span>
          <button
            type="button"
            onClick={onReset}
            disabled={saving}
            className="rounded-lg px-3 py-2 text-sm font-medium text-neutral-text-secondary transition-colors hover:bg-neutral-100 disabled:opacity-50"
          >
            Вернуть как было
          </button>
          <button
            type="button"
            onClick={onSave}
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            <Icon name="save" style={{ fontSize: 18 }} />
            {saving ? "Сохраняем…" : "Сохранить"}
          </button>
        </div>
      ) : null}
    </div>
  );
}

/** Плитки над списком: что уже есть у товаров, а что нейронке ещё искать. */
function SummaryTiles({ node, index }: { node: CatalogCategoryNode; index: CategoryIndex }) {
  const summary = categorySummary(node, index);
  const tiles: { value: string; label: string; tone?: "bad" | "warn" }[] = [
    { value: num(node.product_count), label: pluralWord(node.product_count, "товар", "товара", "товаров") },
    { value: `${summary.filled} из ${summary.total}`, label: "характеристик есть у товаров" },
    { value: String(summary.empty), label: "ни у одного товара", tone: summary.empty > 0 ? "bad" : undefined },
    {
      value: String(summary.withoutCanon),
      label: pluralWord(summary.withoutCanon, "список без канона", "списка без канона", "списков без канона"),
      tone: summary.withoutCanon > 0 ? "warn" : undefined,
    },
  ];
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {tiles.map((tile) => (
        <div key={tile.label} className="rounded-xl bg-[#f0f2f4] p-3">
          <p
            className={`text-xl font-bold tabular-nums ${
              tile.tone === "bad" ? "text-red-600" : tile.tone === "warn" ? "text-amber-700" : "text-neutral-text"
            }`}
          >
            {tile.value}
          </p>
          <p className="mt-0.5 text-xs text-neutral-text-secondary">{tile.label}</p>
        </div>
      ))}
    </div>
  );
}

/**
 * Заполненность у товаров категории — доля от её товаров, в том числе у строки,
 * полученной от группы. Без товаров доли нет вовсе: «0%» там был бы враньём.
 */
function FillCell({ node, attributeId }: { node: CatalogCategoryNode; attributeId: number }) {
  if (!node.is_leaf || node.product_count === 0) {
    return <span className="text-sm text-neutral-text-secondary">Товаров нет</span>;
  }
  const filled = filledIn(node, attributeId);
  if (filled === null) return <span className="text-sm text-neutral-text-secondary">—</span>;
  if (filled === 0) {
    return (
      <span className="flex flex-col items-start gap-0.5">
        <span className="rounded-md bg-amber-50 px-2 py-0.5 text-xs text-amber-800">Нет ни у одного товара</span>
        <span className="text-xs text-neutral-text-secondary">Нейронка поищет в описаниях</span>
      </span>
    );
  }
  const percent = Math.min(100, Math.round((filled / node.product_count) * 100));
  return (
    <span className="flex flex-col gap-1" title={`${num(filled)} из ${num(node.product_count)} товаров`}>
      <span className="h-1.5 overflow-hidden rounded-full bg-[#f0f2f4]">
        <span className="block h-full rounded-full bg-primary" style={{ width: `${Math.max(percent, 2)}%` }} />
      </span>
      <span className="text-xs tabular-nums text-neutral-text-secondary">
        <b className="font-semibold text-neutral-text">{percent}%</b> товаров · {num(filled)}
      </span>
    </span>
  );
}

/** Кнопка словаря: состояние канона и сколько написаний ждут решения. */
function ValuesButton({ row, onOpen }: { row: Row; onOpen: () => void }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex items-center gap-2 rounded-lg border border-neutral-200 bg-white px-2.5 py-1.5 text-left text-sm text-neutral-text transition-colors hover:border-primary hover:text-primary"
    >
      <Icon name="dictionary" className="text-neutral-text-secondary" style={{ fontSize: 18 }} />
      <span className="flex flex-col leading-tight">
        Значения
        <span className="text-xs text-neutral-text-secondary">
          {row.canonical > 0 ? `${num(row.canonical)} в каноне` : "Канон не задан"}
        </span>
      </span>
      {row.pending > 0 ? (
        <span
          className="ml-1 rounded-full bg-amber-100 px-1.5 text-xs font-semibold tabular-nums text-amber-800"
          title="Написаний ждут решения — во всём каталоге"
        >
          {num(row.pending)}
        </span>
      ) : row.canonical > 0 ? (
        <Icon name="check" className="ml-1 text-emerald-600" style={{ fontSize: 16 }} />
      ) : null}
    </button>
  );
}
