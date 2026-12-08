"use client";

import { useMemo, useState } from "react";

import { Icon } from "@/components/icons";
import { num, plural, pluralWord } from "@/lib/format";
import {
  isSpecKind,
  kindLabel,
  type ColorPaletteEntry,
  type DictionaryAttribute,
  type KindChoice,
} from "@/lib/catalog-attributes";
import { suggest } from "@/lib/catalog-attributes-logic";

import { KindChooser } from "./KindChooser";

/**
 * Добавление характеристики в набор категории.
 *
 * Справочник наполняли поставщики: рядом стоят «Цвет» и «Цвет изделия», и
 * поиск, показывающий их на равных, делает выбор между ними случаем. Поэтому
 * подсказки идут тремя группами, и порядок групп — главное здесь:
 *
 *  1. «Уже используется» — заданное хоть в одной категории. Цвет, выбранный для
 *     диванов, находится у кресел первым.
 *  2. «Встречается в товарах» — остальное, серым, по числу товаров.
 *  3. «Создать» — только если точного имени нет нигде.
 *
 * Характеристика поставщика без годного типа (`text`, `bool`) без выбора типа
 * в набор не встаёт: иначе приложение не знало бы, как её показать.
 */

type Props = {
  dictionary: DictionaryAttribute[];
  /** В скольких категориях задана каждая характеристика. */
  usage: Map<number, number>;
  /** Уже в наборе категории, свои и полученные: их не предлагаем. */
  takenIds: Set<number>;
  busy: boolean;
  onPick: (attribute: DictionaryAttribute) => void;
  onAdopt: (attribute: DictionaryAttribute, choice: KindChoice) => void;
  onCreate: (input: { name: string } & KindChoice) => void;
  /** Базовые цвета для выбора типа «Цвет». */
  palette: ColorPaletteEntry[];
  onCreatePaletteColor: (input: { name: string; hex: string }) => Promise<ColorPaletteEntry | null>;
};

type Pending = { type: "adopt"; attribute: DictionaryAttribute } | { type: "create" } | null;

export function AttributePicker({
  dictionary,
  usage,
  takenIds,
  busy,
  onPick,
  onAdopt,
  onCreate,
  palette,
  onCreatePaletteColor,
}: Props) {
  const [query, setQuery] = useState("");
  const [pending, setPending] = useState<Pending>(null);

  const found = useMemo(
    () => suggest(query, dictionary, usage, takenIds),
    [query, dictionary, usage, takenIds],
  );
  const name = query.trim();
  const first = found.used[0]?.attribute ?? found.seen[0] ?? null;

  const reset = () => {
    setQuery("");
    setPending(null);
  };

  const choose = (attribute: DictionaryAttribute) => {
    if (isSpecKind(attribute.kind)) {
      onPick(attribute);
      reset();
    } else {
      setPending({ type: "adopt", attribute });
    }
  };

  const row = (attribute: DictionaryAttribute, note: string, muted: boolean) => (
    <li key={attribute.id}>
      <button
        type="button"
        disabled={busy}
        onClick={() => choose(attribute)}
        className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm transition-colors hover:bg-neutral-100 disabled:opacity-50"
      >
        <Icon name="add" className="text-primary" style={{ fontSize: 16 }} />
        <span
          className={`min-w-0 flex-1 truncate ${muted ? "text-neutral-text-secondary" : "text-neutral-text"}`}
        >
          {attribute.name}
        </span>
        <span className="shrink-0 text-xs text-neutral-text-secondary">
          {isSpecKind(attribute.kind) ? kindLabel(attribute.kind, attribute.unit) : "тип не задан"}
        </span>
        <span className="shrink-0 text-xs tabular-nums text-neutral-text-secondary">{note}</span>
      </button>
    </li>
  );

  return (
    <div className="flex flex-col gap-3 rounded-xl border border-dashed border-neutral-300 p-3">
      <label className="flex items-center gap-2 rounded-lg bg-neutral-100 px-2.5 py-2">
        <Icon name="search" className="text-neutral-400" style={{ fontSize: 18 }} />
        <input
          type="text"
          value={query}
          maxLength={100}
          onChange={(event) => {
            setQuery(event.target.value);
            setPending(null);
          }}
          onKeyDown={(event) => {
            if (event.key !== "Enter") return;
            event.preventDefault();
            if (busy) return;
            if (first) choose(first);
            else if (found.canCreate && name) setPending({ type: "create" });
          }}
          placeholder="Добавить характеристику: начните вводить название"
          aria-label="Добавить характеристику"
          className="min-w-0 flex-1 bg-transparent text-sm outline-none"
        />
      </label>

      {pending?.type === "adopt" ? (
        <div className="flex flex-col gap-2">
          <p className="text-sm text-neutral-text">
            У «{pending.attribute.name}» нет типа для поиска. Выберите, как её показывать.
          </p>
          <KindChooser
            submitLabel="Добавить"
            busy={busy}
            palette={palette}
            onCreatePaletteColor={onCreatePaletteColor}
            onSubmit={(choice) => {
              onAdopt(pending.attribute, choice);
              reset();
            }}
            onCancel={() => setPending(null)}
          />
        </div>
      ) : null}

      {pending?.type === "create" ? (
        <div className="flex flex-col gap-2">
          <p className="text-sm text-neutral-text">
            Новая характеристика «{name}». Название пишется без единицы измерения: для неё
            есть отдельное поле.
          </p>
          <KindChooser
            submitLabel="Создать и добавить"
            busy={busy}
            palette={palette}
            onCreatePaletteColor={onCreatePaletteColor}
            onSubmit={(choice) => {
              onCreate({ name, ...choice });
              reset();
            }}
            onCancel={() => setPending(null)}
          />
        </div>
      ) : null}

      {!pending && name ? (
        <>
          {found.used.length > 0 ? (
            <section className="flex flex-col gap-1">
              <h4 className="px-2 text-xs font-semibold text-neutral-text-secondary">
                Уже используется
              </h4>
              <ul className="flex flex-col gap-0.5">
                {found.used.map(({ attribute, categories }) =>
                  row(
                    attribute,
                    `в ${num(categories)} ${pluralWord(categories, "категории", "категориях", "категориях")}`,
                    false,
                  ),
                )}
              </ul>
            </section>
          ) : null}

          {found.seen.length > 0 ? (
            <section className="flex flex-col gap-1">
              <h4 className="px-2 text-xs font-semibold text-neutral-text-secondary">
                Встречается в товарах
              </h4>
              <ul className="flex flex-col gap-0.5">
                {found.seen.map((attribute) =>
                  row(attribute, plural(attribute.product_count, "товар", "товара", "товаров"), true),
                )}
              </ul>
            </section>
          ) : null}

          {found.canCreate ? (
            <button
              type="button"
              onClick={() => setPending({ type: "create" })}
              className="flex items-center gap-2 self-start rounded-lg px-2 py-1.5 text-sm font-medium text-primary transition-colors hover:bg-primary/5"
            >
              <Icon name="add" style={{ fontSize: 18 }} />
              Создать «{name}»
            </button>
          ) : null}

          {!found.canCreate && found.used.length === 0 && found.seen.length === 0 ? (
            <p className="px-2 text-sm text-neutral-text-secondary">
              «{name}» уже есть в этой категории.
            </p>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
