"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { num, plural } from "@/lib/format";
import {
  decideValue,
  fetchMappings,
  fetchQueueExamples,
  fetchValueUsage,
  setValueCanonical,
  type AttributeKind,
  type AttributeValueUsage,
  type QueueExample,
  type ValueDecision,
  type ValueMapping,
} from "@/lib/catalog-attributes";
import {
  dictionaryView,
  notValueConfirm,
  type CanonValue,
  type DictionaryView,
  type PendingValue,
} from "@/lib/catalog-attributes-logic";
import { tablistKeyDown } from "@/components/cabinet/tablist";

/**
 * Словарь значений одной характеристики — шторка поверх карточки категории.
 *
 * Три вкладки, потому что это три разных дела. «Ждут решения» — очередь: что
 * есть у товаров, но не сведено к канону; по каждой строке здесь же решают, и
 * подходящее действие стоит первой кнопкой. «Канон» — значения, которыми
 * отвечает нейронка и из которых строится фильтр; написания, сведённые в
 * каждое, свёрнуты под ним и раскрываются таблицей. Раньше они шли сплошной
 * строкой под значением, и у «Бежевого» с его полусотней написаний это была
 * стена текста. «Решения» — что признано «не значением».
 *
 * Шторкой, а не внутри строки характеристики: словарь длиннее всей карточки,
 * и раскрытый в ней он уносил список характеристик за экран.
 *
 * Решение сразу перевешивает товары и дальше применяется само — при каждом
 * импорте и сохранении карточки (NEC-591), поэтому фид его уже не вернёт.
 * Разбор — `services/api-server/docs/plans/2026-09-23-attribute-value-normalization-design.md`.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  attributeId: number | null;
  name: string;
  kind: AttributeKind;
  /** Категория карточки: по умолчанию товары считаются только в её ветке. */
  categoryId: number;
  categoryName: string;
  /** Решение принято: карточке пора перечитать счётчики. */
  onDecided?: () => void;
};

type Tab = "queue" | "canon" | "decisions";

/** Первые строки очереди. Остальное — по кнопке: у «Стиля» их сотни. */
const PENDING_PAGE = 40;

export function ValueDictionarySheet({
  open,
  onClose,
  attributeId,
  name,
  kind,
  categoryId,
  categoryName,
  onDecided,
}: Props) {
  const toast = useToast();
  const confirm = useConfirm();
  const [scope, setScope] = useState<"category" | "catalog">("category");
  const [values, setValues] = useState<AttributeValueUsage[] | null>(null);
  const [mappings, setMappings] = useState<ValueMapping[]>([]);
  const [examples, setExamples] = useState<Map<number, QueueExample[]>>(new Map());
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [tab, setTab] = useState<Tab | null>(null);
  const [shown, setShown] = useState(PENDING_PAGE);
  const [busyId, setBusyId] = useState<number | null>(null);

  const load = useCallback(async () => {
    if (attributeId === null) return;
    setError(null);
    try {
      const [nextValues, nextMappings, nextExamples] = await Promise.all([
        fetchValueUsage(attributeId, scope === "category" ? categoryId : null),
        fetchMappings(attributeId),
        // Примеры — подсказка, а не условие: без них словарь всё равно рабочий.
        fetchQueueExamples(attributeId).catch(() => new Map<number, QueueExample[]>()),
      ]);
      setValues(nextValues);
      setMappings(nextMappings);
      setExamples(nextExamples);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Не удалось загрузить значения.");
    }
  }, [attributeId, categoryId, scope]);

  // Другая характеристика — чистый лист: вкладку выберет её собственная очередь.
  useEffect(() => {
    setTab(null);
    setQuery("");
    setScope("category");
  }, [attributeId]);

  useEffect(() => {
    if (!open) return;
    setValues(null);
    setShown(PENDING_PAGE);
    void load();
  }, [open, load]);

  const view = useMemo(
    () => (values ? dictionaryView(values, kind, query, mappings) : null),
    [values, kind, query, mappings],
  );

  // Есть что решать — открывается очередь, нечего — канон.
  const activeTab: Tab = tab ?? (view && view.pending.length > 0 ? "queue" : "canon");

  const uncanonize = async (value: AttributeValueUsage) => {
    setBusyId(value.id);
    try {
      await setValueCanonical(value.id, false);
      toast(`«${value.display_value}» убрано из канона`);
      await load();
      onDecided?.();
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Не удалось сохранить.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const decide = async (value: AttributeValueUsage, decision: Omit<ValueDecision, "value_id">, done: string) => {
    // «Не значение» снимает значение у всех товаров разом — спросить сначала.
    if (
      decision.action === "not_value" &&
      !(await confirm(notValueConfirm(value.display_value, value.product_count)))
    ) {
      return;
    }
    setBusyId(value.id);
    try {
      const { products } = await decideValue({ value_id: value.id, ...decision });
      toast(products > 0 ? `${done}: ${plural(products, "товар", "товара", "товаров")}` : done);
      await load();
      onDecided?.();
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Не удалось сохранить решение.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const decisions = mappings.filter((m) => m.action !== "skip").length;
  const tabs: [Tab, string, number | null][] = [
    ["queue", "Ждут решения", view ? view.pending.length : null],
    ["canon", "Канон", view ? view.canon.length : null],
    ["decisions", "Решения", decisions],
  ];

  const toolbar = (
    <div className="flex flex-col gap-3">
      <div
        role="tablist"
      onKeyDown={tablistKeyDown}
        aria-label="Разделы словаря"
        className="flex flex-wrap gap-1 border-b border-gray-100"
      >
        {tabs.map(([key, label, count]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={activeTab === key}
            onClick={() => setTab(key)}
            className={`-mb-px flex shrink-0 items-center gap-1.5 border-b-2 px-2.5 pb-2.5 pt-3 text-sm transition-colors ${
              activeTab === key
                ? "border-primary font-semibold text-primary"
                : "border-transparent text-neutral-text-secondary hover:text-neutral-text"
            }`}
          >
            {label}
            {count !== null ? (
              <span
                className={`rounded-full px-1.5 text-xs font-semibold tabular-nums ${
                  key === "queue" && count > 0
                    ? "bg-amber-100 text-amber-800"
                    : "bg-neutral-100 text-neutral-text-secondary"
                }`}
              >
                {num(count)}
              </span>
            ) : null}
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div
          role="group"
          aria-label="Где считать товары"
          className="flex rounded-lg bg-neutral-100 p-0.5 text-xs font-medium"
        >
          {(
            [
              ["category", `В «${categoryName}»`],
              ["catalog", "Во всём каталоге"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              aria-pressed={scope === key}
              onClick={() => setScope(key)}
              className={`rounded-md px-2.5 py-1 transition-colors ${
                scope === key
                  ? "bg-white text-neutral-text shadow-sm"
                  : "text-neutral-text-secondary hover:text-neutral-text"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <label className="flex min-w-48 flex-1 items-center gap-2 rounded-lg bg-neutral-100 px-2.5 py-1.5">
          <Icon name="search" className="text-neutral-400" style={{ fontSize: 16 }} />
          <input
            type="search"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setShown(PENDING_PAGE);
            }}
            placeholder="Найти значение или написание"
            aria-label="Найти значение или написание"
            className="min-w-0 flex-1 bg-transparent text-sm outline-none"
          />
        </label>
      </div>
    </div>
  );

  const footer = (
    <p className="flex items-start gap-2 text-xs leading-relaxed text-neutral-text-secondary">
      <Icon name="info" className="mt-0.5 shrink-0" style={{ fontSize: 14 }} />
      <span>
        Регистр, лишние пробелы и «ё/е» не различаются. Наборы режутся по «;»{kind === "color" ? " и «/»" : ""}.
        Решение по написанию действует на всех товарах сразу и при каждом следующем импорте.
      </span>
    </p>
  );

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={name}
      subtitle="Словарь значений · общий на весь каталог"
      wide
      toolbar={toolbar}
      footer={footer}
    >
      {error ? (
        <p className="flex flex-wrap items-center gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">
          {error}
          <button type="button" onClick={() => void load()} className="font-semibold underline">
            Повторить
          </button>
        </p>
      ) : !view ? (
        <p className="text-sm text-neutral-text-secondary">Загружаем значения…</p>
      ) : activeTab === "queue" ? (
        <QueueTab
          view={view}
          kind={kind}
          query={query}
          scopeLabel={scope === "category" ? " в этой ветке" : ""}
          examples={examples}
          shown={shown}
          busyId={busyId}
          onMore={() => setShown((n) => n + PENDING_PAGE)}
          onDecide={(value, decision, done) => void decide(value, decision, done)}
        />
      ) : activeTab === "canon" ? (
        <CanonTab
          canon={view.canon}
          kind={kind}
          query={query}
          scope={scope}
          busyId={busyId}
          onUncanonize={(value) => void uncanonize(value)}
        />
      ) : (
        <DecisionsTab mappings={mappings} notValues={view.notValues} />
      )}
    </BottomSheet>
  );
}

// ── Очередь ─────────────────────────────────────────────────────────────────

function QueueTab({
  view,
  kind,
  query,
  scopeLabel,
  examples,
  shown,
  busyId,
  onMore,
  onDecide,
}: {
  view: DictionaryView;
  kind: AttributeKind;
  query: string;
  scopeLabel: string;
  examples: Map<number, QueueExample[]>;
  shown: number;
  busyId: number | null;
  onMore: () => void;
  onDecide: (value: AttributeValueUsage, decision: Omit<ValueDecision, "value_id">, done: string) => void;
}) {
  if (view.pending.length === 0) {
    return (
      <p className="rounded-xl bg-neutral-50 px-4 py-3 text-sm text-neutral-text-secondary">
        {query ? "Ничего не нашлось." : "Всё, что есть у товаров, уже в каноне."}
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-neutral-text-secondary">
        {plural(view.pending.length, "написание", "написания", "написаний")} у{" "}
        {plural(view.pendingProducts, "товара", "товаров", "товаров")}, по убыванию числа товаров.
      </p>
      <ul className="flex flex-col gap-2.5">
        {view.pending.slice(0, shown).map((item) => (
          <PendingCard
            key={item.value.id}
            item={item}
            kind={kind}
            canon={view.canon}
            examples={examples.get(item.value.id) ?? []}
            busy={busyId === item.value.id}
            onDecide={(decision, done) => onDecide(item.value, decision, done)}
          />
        ))}
      </ul>
      {view.pending.length > shown ? (
        <button type="button" onClick={onMore} className="self-start text-sm font-medium text-primary hover:underline">
          Показать ещё {Math.min(PENDING_PAGE, view.pending.length - shown)} из {view.pending.length - shown}
        </button>
      ) : null}
      {view.idle > 0 ? (
        <p className="text-xs text-neutral-text-secondary">
          И ещё {plural(view.idle, "значение", "значения", "значений")} без товаров{scopeLabel} — разбирать там
          нечего.
        </p>
      ) : null}
    </div>
  );
}

function PendingCard({
  item,
  kind,
  canon,
  examples,
  busy,
  onDecide,
}: {
  item: PendingValue;
  kind: AttributeKind;
  canon: CanonValue[];
  examples: QueueExample[];
  busy: boolean;
  onDecide: (decision: Omit<ValueDecision, "value_id">, done: string) => void;
}) {
  const { value, hint, skipped } = item;
  const [picking, setPicking] = useState(false);

  // Главное действие — то, что подсказывает правило: разложить набор, у
  // которого нашлась каждая часть, или свести к тому, на что похоже.
  const split =
    hint.kind === "parts" && hint.parts.every((p) => p.canonId !== null)
      ? hint.parts.map((p) => ({ id: p.canonId as number, name: p.canon as string }))
      : null;
  const single = hint.kind === "same" || hint.kind === "similar" ? { id: hint.canonId, name: hint.canon } : null;
  const hexById = new Map(canon.map((c) => [c.id, c.color_hex]));
  const exampleNames = [...new Set(examples.map((e) => e.name))].slice(0, 2);

  return (
    <li className="flex flex-col gap-2 rounded-xl border border-neutral-200 px-3.5 py-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="min-w-0 font-medium text-neutral-text">{value.display_value}</span>
        {skipped ? (
          <span
            className="rounded bg-amber-50 px-1.5 text-xs text-amber-800"
            title="Нейронка не взялась решить: нужен человек"
          >
            нейронка не уверена
          </span>
        ) : null}
        <span className="ml-auto whitespace-nowrap text-xs tabular-nums text-neutral-text-secondary">
          {plural(value.product_count, "товар", "товара", "товаров")}
        </span>
      </div>

      {exampleNames.length > 0 ? (
        <p className="text-xs text-neutral-text-secondary">Например: {exampleNames.join("; ")}</p>
      ) : null}

      {hint.kind === "parts" && !split ? (
        <p className="flex flex-wrap items-center gap-1 text-xs text-neutral-text-secondary">
          Набор:
          {hint.parts.map((part, i) => (
            <span key={`${part.text}-${i}`} className="flex items-center gap-1">
              {i > 0 ? <span aria-hidden="true">+</span> : null}
              {part.canon ? (
                <b className="font-semibold text-emerald-700">{part.canon}</b>
              ) : (
                <span className="rounded bg-amber-50 px-1 text-amber-800" title="Такого значения в каноне нет">
                  {part.text}?
                </span>
              )}
            </span>
          ))}
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-1.5">
        {split ? (
          <DecisionButton
            primary
            busy={busy}
            onClick={() => onDecide({ action: "map", canonical_value_ids: split.map((p) => p.id) }, "Разложено")}
          >
            Разложить: {split.map((p) => p.name).join(" + ")}
          </DecisionButton>
        ) : single ? (
          <DecisionButton
            primary
            busy={busy}
            onClick={() => onDecide({ action: "map", canonical_value_ids: [single.id] }, "Сведено")}
          >
            {kind === "color" ? <ColorDot hex={hexById.get(single.id) ?? null} /> : null}
            Свести к «{single.name}»
          </DecisionButton>
        ) : null}

        {canon.length > 0 ? (
          <DecisionButton busy={busy} active={picking} onClick={() => setPicking((p) => !p)}>
            Выбрать из канона
            <Icon name={picking ? "keyboard_arrow_up" : "keyboard_arrow_down"} style={{ fontSize: 16 }} />
          </DecisionButton>
        ) : null}

        {hint.kind === "parts" ? null : kind === "color" ? (
          <span
            className="px-1 text-xs text-neutral-text-secondary"
            title="Цвету в каноне нужен образец: его задают через тип «Цвет»"
          >
            в канон — через образец
          </span>
        ) : (
          <DecisionButton
            busy={busy}
            onClick={() => onDecide({ action: "canonize" }, `«${value.display_value}» — в каноне`)}
          >
            В канон
          </DecisionButton>
        )}

        <DecisionButton
          danger
          busy={busy}
          title="Это не значение характеристики: у товаров его не будет, а новые такие импорт не запишет"
          onClick={() => onDecide({ action: "not_value" }, "Убрано у товаров")}
        >
          Не значение
        </DecisionButton>
      </div>

      {picking ? (
        <CanonPicker
          canon={canon}
          kind={kind}
          busy={busy}
          onPick={(target) => {
            setPicking(false);
            onDecide({ action: "map", canonical_value_ids: [target.id] }, `Сведено к «${target.display_value}»`);
          }}
        />
      ) : null}
    </li>
  );
}

/**
 * Выбор значения канона, к которому свести.
 *
 * Раскрывается внутри карточки, а не всплывает: шторка прокручивается, и
 * всплывающий список обрезался бы её краем — ровно так `<select>` в узкой
 * строке прятал половину «Свести к…», а многоточие в подписи само читалось
 * как обрезанная кнопка. Здесь каждое значение видно целиком, с
 * образцом и числом товаров, а длинный канон ищется по первым буквам.
 */
function CanonPicker({
  canon,
  kind,
  busy,
  onPick,
}: {
  canon: CanonValue[];
  kind: AttributeKind;
  busy: boolean;
  onPick: (value: CanonValue) => void;
}) {
  const [filter, setFilter] = useState("");
  const needle = filter.trim().toLowerCase().replaceAll("ё", "е");
  const shown = canon.filter(
    (c) => !needle || c.display_value.toLowerCase().replaceAll("ё", "е").includes(needle),
  );

  return (
    <div className="flex flex-col gap-2 rounded-lg bg-neutral-50 p-2">
      {canon.length > 8 ? (
        <label className="flex items-center gap-2 rounded-lg bg-white px-2.5 py-1.5">
          <Icon name="search" className="text-neutral-400" style={{ fontSize: 16 }} />
          <input
            type="search"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            placeholder="Найти в каноне"
            aria-label="Найти в каноне"
            className="min-w-0 flex-1 bg-transparent text-sm outline-none"
          />
        </label>
      ) : null}
      {shown.length === 0 ? (
        <p className="px-1 py-1 text-sm text-neutral-text-secondary">В каноне такого нет.</p>
      ) : (
        <ul className="grid grid-cols-1 gap-1 sm:grid-cols-2">
          {shown.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                disabled={busy}
                onClick={() => onPick(c)}
                className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm transition-colors hover:bg-white disabled:opacity-50"
              >
                {kind === "color" ? <ColorDot hex={c.color_hex} /> : null}
                <span className="min-w-0 flex-1 text-neutral-text">{c.display_value}</span>
                <span className="shrink-0 text-xs tabular-nums text-neutral-text-secondary">
                  {num(c.product_count)}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ── Канон ───────────────────────────────────────────────────────────────────

function CanonTab({
  canon,
  kind,
  query,
  scope,
  busyId,
  onUncanonize,
}: {
  canon: CanonValue[];
  kind: AttributeKind;
  query: string;
  scope: "category" | "catalog";
  busyId: number | null;
  onUncanonize: (value: CanonValue) => void;
}) {
  const [openIds, setOpenIds] = useState<Set<number>>(new Set());

  if (canon.length === 0) {
    return (
      <p className="rounded-xl bg-neutral-50 px-4 py-3 text-sm text-neutral-text-secondary">
        {query
          ? "Среди канона такого нет."
          : "Канон не задан: нейронке не к чему приводить значения. Откройте «Ждут решения» и отметьте частые значения кнопкой «В канон»."}
      </p>
    );
  }

  const used = canon.filter((c) => c.product_count > 0);
  const unused = canon.filter((c) => c.product_count === 0);
  // Поиск по написанию раскрывает строки: иначе совпадение спрятано под свёрнутой.
  const forcedOpen = query.trim() !== "";
  const toggle = (id: number) =>
    setOpenIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const list = (items: CanonValue[]) => (
    <ul className="flex flex-col divide-y divide-gray-100">
      {items.map((value) => (
        <CanonRow
          key={value.id}
          value={value}
          kind={kind}
          open={forcedOpen || openIds.has(value.id)}
          busy={busyId === value.id}
          onToggle={() => toggle(value.id)}
          onUncanonize={() => onUncanonize(value)}
        />
      ))}
    </ul>
  );

  return (
    <div className="flex flex-col gap-2">
      {used.length > 0 ? list(used) : null}
      {unused.length > 0 ? (
        <>
          <h3 className="mt-3 text-xs font-semibold uppercase tracking-wide text-neutral-text-secondary">
            {scope === "category" ? "Нет у товаров этой ветки" : "Ни у одного товара"} · {unused.length}
          </h3>
          {list(unused)}
        </>
      ) : null}
    </div>
  );
}

function CanonRow({
  value,
  kind,
  open,
  busy,
  onToggle,
  onUncanonize,
}: {
  value: CanonValue;
  kind: AttributeKind;
  open: boolean;
  busy: boolean;
  onToggle: () => void;
  onUncanonize: () => void;
}) {
  const aliases = value.aliases.length;
  const idle = value.product_count === 0;
  return (
    <li>
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onToggle}
          disabled={aliases === 0}
          aria-expanded={aliases > 0 ? open : undefined}
          className="flex min-w-0 flex-1 items-center gap-3 rounded-lg px-1 py-2 text-left transition-colors enabled:hover:bg-neutral-50"
        >
          {kind === "color" ? <ColorDot hex={value.color_hex} size="md" /> : null}
          <span className={`min-w-0 flex-1 truncate ${idle ? "text-neutral-400" : "text-neutral-text"}`}>
            {value.display_value}
          </span>
          <span
            className="w-16 shrink-0 text-right text-sm tabular-nums text-neutral-text-secondary"
            title="Товаров с этим значением"
          >
            {num(value.product_count)}
          </span>
          <span
            className={`hidden w-36 shrink-0 items-center justify-end gap-0.5 text-sm sm:flex ${
              aliases > 0 ? "text-primary" : "text-neutral-400"
            }`}
          >
            {aliases > 0 ? plural(aliases, "написание", "написания", "написаний") : "написаний нет"}
            {aliases > 0 ? (
              <Icon name={open ? "keyboard_arrow_up" : "keyboard_arrow_down"} style={{ fontSize: 16 }} />
            ) : null}
          </span>
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onUncanonize}
          aria-label={`Убрать «${value.display_value}» из канона`}
          title="Убрать из канона"
          className="shrink-0 rounded-lg p-1 text-neutral-300 transition-colors hover:bg-neutral-100 hover:text-red-600 disabled:opacity-50"
        >
          <Icon name="close" style={{ fontSize: 16 }} />
        </button>
      </div>

      {open && aliases > 0 ? (
        <table className="mb-2 ml-8 w-[calc(100%-2rem)] text-sm">
          <tbody className="divide-y divide-gray-100">
            {value.aliases.map((alias) => (
              <tr key={alias.raw_key}>
                <td className="py-1.5 pr-3 text-neutral-text">
                  {alias.raw_key}
                  {alias.also.length > 0 ? (
                    <span className="text-xs text-neutral-text-secondary"> + {alias.also.join(", ")}</span>
                  ) : null}
                </td>
                <td className="w-24 py-1.5 text-right">
                  {alias.decided_by === "ai" ? (
                    <span className="rounded bg-indigo-50 px-1.5 text-xs text-indigo-700">нейронка</span>
                  ) : null}
                </td>
                <td className="w-24 whitespace-nowrap py-1.5 text-right text-xs tabular-nums text-neutral-text-secondary">
                  {plural(alias.product_count, "товар", "товара", "товаров")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </li>
  );
}

// ── Решения ─────────────────────────────────────────────────────────────────

function DecisionsTab({
  mappings,
  notValues,
}: {
  mappings: ValueMapping[];
  notValues: DictionaryView["notValues"];
}) {
  const mapped = mappings.filter((m) => m.action === "map");
  const products = mappings.reduce((sum, m) => (m.action === "skip" ? sum : sum + m.product_count), 0);

  if (mapped.length === 0 && notValues.length === 0) {
    return (
      <p className="rounded-xl bg-neutral-50 px-4 py-3 text-sm text-neutral-text-secondary">
        Решений по написаниям пока нет.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-4 text-sm">
      <p className="text-neutral-text-secondary">
        {plural(mapped.length + notValues.length, "решение", "решения", "решений")},{" "}
        {plural(products, "товар", "товара", "товаров")}. Каждое применено к товарам и повторяется при каждом
        импорте.
      </p>

      <section className="flex flex-col gap-1">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-neutral-text-secondary">
          Сведено к канону · {mapped.length}
        </h3>
        <p className="text-neutral-text-secondary">
          Лежат под значениями на вкладке «Канон»: откройте строку, чтобы увидеть написания.
        </p>
      </section>

      {notValues.length > 0 ? (
        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-neutral-text-secondary">
            Не значение · {notValues.length}
          </h3>
          <p className="text-neutral-text-secondary">У товаров их больше нет, а новые такие импорт не запишет.</p>
          <ul className="flex flex-wrap gap-1.5">
            {notValues.map((a) => (
              <li
                key={a.raw_key}
                className="rounded-md border border-dashed border-neutral-300 px-2 py-0.5 text-xs text-neutral-text-secondary"
              >
                <span className="text-neutral-text line-through">{a.raw_key}</span> · {num(a.product_count)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

// ── Мелочи ──────────────────────────────────────────────────────────────────

function DecisionButton({
  children,
  busy,
  primary = false,
  danger = false,
  active = false,
  title,
  onClick,
}: {
  children: React.ReactNode;
  busy: boolean;
  primary?: boolean;
  danger?: boolean;
  active?: boolean;
  title?: string;
  onClick: () => void;
}) {
  const look = primary
    ? "border-primary bg-primary font-semibold text-white hover:bg-primary-dark"
    : danger
      ? "border-neutral-200 bg-white text-red-600 hover:border-red-300"
      : active
        ? "border-primary bg-primary/10 text-primary"
        : "border-neutral-200 bg-white text-neutral-text hover:border-primary hover:text-primary";
  return (
    <button
      type="button"
      disabled={busy}
      title={title}
      onClick={onClick}
      className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-left text-sm transition-colors disabled:opacity-50 ${primary ? "" : "whitespace-nowrap"} ${look}`}
    >
      {children}
    </button>
  );
}

function ColorDot({ hex, size = "sm" }: { hex: string | null; size?: "sm" | "md" }) {
  const box = size === "md" ? "size-[18px]" : "size-3";
  return hex ? (
    <span
      aria-hidden="true"
      className={`${box} shrink-0 rounded-full border border-black/15`}
      style={{ backgroundColor: hex }}
    />
  ) : (
    <span
      aria-hidden="true"
      title="Образца нет"
      className={`${box} shrink-0 rounded-full border border-dashed border-neutral-300`}
    />
  );
}
