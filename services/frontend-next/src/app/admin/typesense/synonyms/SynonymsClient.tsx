"use client";

import { Tabs } from "@/components/admin/Tabs";
import { useCallback, useEffect, useMemo, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { plural } from "@/lib/format";
import {
  deleteSynonym,
  externalSet,
  fetchSynonyms,
  linkSynonymSet,
  ownSynonymSet,
  saveSynonym,
  syncState,
  syncSynonyms,
  TYPESENSE_COLLECTIONS,
  typesenseCollectionLabel,
  type SynonymRow,
  type SyncReport,
  type SyncSource,
  type SyncState,
} from "@/lib/typesense-admin";

import { SyncSheet, syncReportText } from "../_shared/SyncSheet";
import {
  EmptyBlock,
  ErrorBlock,
  GhostButton,
  IconButton,
  ListFilters,
  RowActions,
  PrimaryButton,
  ReportBanner,
  SearchField,
  Skeleton,
  StateChip,
  StateCounters,
  StateLegend,
  Toolbar,
  ToolbarField,
} from "../_shared/ui";

/**
 * Словари синонимов по коллекциям.
 *
 * Два вида записи, и путать их нельзя. Двунаправленный набор приравнивает слова
 * друг к другу: спросили «софу», нашли и «диван». Односторонний сводит всё к
 * одному корню: «софа» ведёт к «дивану», а «диван» к «софе» нет. От этого
 * зависит выдача, поэтому вид виден на карточке, а не только в форме.
 *
 * Ещё запись бывает не в своём наборе. Свой набор коллекции Typesense зовёт
 * `{коллекция}_synonyms_index`; кроме него бывают общие наборы, привязанные
 * сразу к нескольким коллекциям. Такие правятся другой ручкой, и адрес
 * выбирается по имени набора, а не по коллекции на экране. Записать общий набор
 * через коллекцию значит завести рядом второй, который никто не искал.
 *
 * Список просится с обеих сторон сразу и сужается здесь: иначе «в Typesense
 * записи нет» и «мы туда не смотрели» слились бы в один ярлык.
 */

type Screen = "loading" | "ready" | "error";
type SourceFilter = "all" | "db" | "typesense";
type Kind = "both" | "oneway";

const SOURCE_TABS: { value: SourceFilter; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "db", label: "В базе" },
  { value: "typesense", label: "В Typesense" },
];

type Draft = {
  name: string;
  kind: Kind;
  root: string;
  values: string;
  locale: string;
  symbols: string;
  /** Набор, если запись лежит не в своём. От него зависит адрес записи. */
  set: string | null;
  isNew: boolean;
};

const NEW_DRAFT: Draft = {
  name: "",
  kind: "both",
  root: "",
  values: "",
  locale: "ru",
  symbols: "",
  set: null,
  isNew: true,
};

export function SynonymsClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [collection, setCollection] = useState(TYPESENSE_COLLECTIONS[0].name);
  const [rows, setRows] = useState<SynonymRow[]>([]);
  const [screen, setScreen] = useState<Screen>("loading");
  const [error, setError] = useState("");

  const [query, setQuery] = useState("");
  const [source, setSource] = useState<SourceFilter>("all");
  const [status, setStatus] = useState<SyncState | "all">("all");

  const [draft, setDraft] = useState<Draft | null>(null);
  const [syncOpen, setSyncOpen] = useState(false);
  const [linking, setLinking] = useState<string | null>(null);
  const [report, setReport] = useState<{ ok: boolean; title: string; text: string } | null>(null);

  const load = useCallback(async (name: string) => {
    setScreen("loading");
    try {
      setRows(await fetchSynonyms(name));
      setScreen("ready");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Не удалось загрузить синонимы.");
      setScreen("error");
    }
  }, []);

  useEffect(() => {
    void load(collection);
  }, [load, collection]);

  const key = (row: SynonymRow) => `${row.typesense_set ?? ""}:${row.name}`;

  const states = useMemo(
    () => new Map(rows.map((row) => [key(row), syncState(row)] as const)),
    [rows],
  );

  const visible = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase("ru");
    return rows.filter((row) => {
      if (source === "db" && !row.in_db) return false;
      if (source === "typesense" && row.in_typesense !== true) return false;
      if (status !== "all" && states.get(key(row)) !== status) return false;
      if (!needle) return true;
      return [row.name, row.value?.root ?? "", ...(row.value?.synonyms ?? [])]
        .join(" ")
        .toLocaleLowerCase("ru")
        .includes(needle);
    });
  }, [rows, query, source, status, states]);

  const counters = useMemo(() => {
    const all = [...states.values()];
    const count = (state: SyncState) => all.filter((s) => s === state).length;
    return [
      { state: "all" as const, label: "Все", count: rows.length },
      { state: "synced" as const, label: "Совпадают", count: count("synced") },
      { state: "drift" as const, label: "Значения разные", count: count("drift") },
      { state: "db_only" as const, label: "Только в базе", count: count("db_only") },
      { state: "ts_only" as const, label: "Только в Typesense", count: count("ts_only") },
    ];
  }, [rows.length, states]);

  const oneWayCount = rows.filter((row) => Boolean(row.value?.root)).length;

  const resetFilters = () => {
    setQuery("");
    setSource("all");
    setStatus("all");
  };

  const onDelete = async (row: SynonymRow) => {
    const set = externalSet(row, collection);
    const where = set ?? ownSynonymSet(collection);
    const ok = await confirm({
      title: "Удалить синоним?",
      message: `Набор ${row.name} пропадёт из ${where}. Поиск перестанет считать эти слова равнозначными. Восстановить его можно будет только набрав слова заново.`,
      confirmLabel: "Удалить",
      danger: true,
      icon: "delete",
    });
    if (!ok) return;
    try {
      await deleteSynonym(collection, row.name, set);
      setRows((prev) => prev.filter((item) => key(item) !== key(row)));
      toast("Синоним удалён");
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Не удалось удалить синоним.", "error");
    }
  };

  /**
   * Привязка общего набора к коллекции. Отвязка это потеря настройки поиска:
   * набор остаётся, но коллекция перестаёт его применять, и понять это по
   * выдаче трудно. Поэтому спрашиваем.
   */
  const onToggleLink = async (row: SynonymRow, set: string, linked: boolean) => {
    if (linked) {
      const ok = await confirm({
        title: "Отвязать набор?",
        message: `Набор ${set} останется, но коллекция ${typesenseCollectionLabel(collection)} перестанет применять его синонимы. Выдача изменится сразу.`,
        confirmLabel: "Отвязать",
        danger: true,
        icon: "link_off",
      });
      if (!ok) return;
    }
    setLinking(key(row));
    try {
      await linkSynonymSet(set, collection, !linked);
      toast(linked ? "Набор отвязан от коллекции" : "Набор привязан к коллекции");
      await load(collection);
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Не удалось изменить привязку.", "error");
    } finally {
      setLinking(null);
    }
  };

  const onSyncDone = (result: SyncReport, direction: SyncSource) => {
    setReport({
      ok: result.total_errors === 0,
      title: direction === "db" ? "Typesense обновлён из базы" : "База обновлена из Typesense",
      text: syncReportText(result),
    });
    void load(collection);
  };

  return (
    <AdminPage
      title="Синонимы поиска"
      description="Словари равнозначных слов. У каждой коллекции свой словарь, он хранится в базе и уезжает в Typesense."
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <GhostButton icon="sync" onClick={() => setSyncOpen(true)}>
            Синхронизировать
          </GhostButton>
          <PrimaryButton icon="add" onClick={() => setDraft(NEW_DRAFT)}>
            Добавить
          </PrimaryButton>
        </div>
      }
    >
      {report ? (
        <ReportBanner
          ok={report.ok}
          title={report.title}
          text={report.text}
          onClose={() => setReport(null)}
        />
      ) : null}

      <Toolbar>
        <div className="flex flex-col gap-3 xl:flex-row xl:items-end">
          <label className="w-full min-w-0 xl:max-w-[15rem]">
            <span className="mb-1.5 block text-xs font-semibold text-neutral-text-secondary">
              Коллекция
            </span>
            <select
              value={collection}
              onChange={(e) => {
                setCollection(e.target.value);
                setStatus("all");
              }}
              className="h-10 w-full rounded-lg border-none bg-[#f0f2f4] px-3 text-sm font-semibold text-neutral-text transition-colors focus:bg-white focus:ring-2 focus:ring-primary"
            >
              {TYPESENSE_COLLECTIONS.map((item) => (
                <option key={item.name} value={item.name}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>

          <SearchField
            value={query}
            onChange={setQuery}
            label="Поиск по имени и словам"
            placeholder="Например: sofa или диван"
          />

          <ListFilters
            count={source === "all" ? 0 : 1}
            onReset={() => setSource("all")}
            aside={
              <div className="flex items-center gap-3 xl:ml-auto">
                <p className="text-xs text-neutral-text-secondary" aria-live="polite">
                  {plural(visible.length, "синоним", "синонима", "синонимов")}
                </p>
                <IconButton
                  icon="refresh"
                  label="Обновить список"
                  onClick={() => void load(collection)}
                />
              </div>
            }
          >
            <ToolbarField label="Где лежит">
              <Tabs
                value={source}
                options={SOURCE_TABS}
                onChange={setSource}
                ariaLabel="Где лежит синоним"
              />
            </ToolbarField>
          </ListFilters>
        </div>

        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-neutral-border/70 pt-3">
          <StateCounters counts={counters} value={status} onChange={setStatus} />
          <span className="text-xs text-neutral-text-secondary">
            Односторонних: {plural(oneWayCount, "набор", "набора", "наборов")}
          </span>
        </div>
      </Toolbar>

      {screen === "loading" ? <Skeleton /> : null}

      {screen === "error" ? (
        <ErrorBlock
          title="Не удалось загрузить синонимы"
          message={error}
          onRetry={() => void load(collection)}
        />
      ) : null}

      {screen === "ready" && rows.length === 0 ? (
        <EmptyBlock
          icon="dictionary"
          title="Синонимов пока нет"
          text={`Для коллекции ${typesenseCollectionLabel(collection)} словарь пуст. Создайте набор или заберите готовые из Typesense.`}
          action={
            <PrimaryButton icon="add" onClick={() => setDraft(NEW_DRAFT)}>
              Добавить синоним
            </PrimaryButton>
          }
        />
      ) : null}

      {screen === "ready" && rows.length > 0 && visible.length === 0 ? (
        <EmptyBlock
          icon="search_off"
          title="Ничего не нашлось"
          text="Измените запрос или сбросьте отбор."
          action={
            <button
              type="button"
              onClick={resetFilters}
              className="text-sm font-bold text-primary hover:text-primary-dark"
            >
              Сбросить отбор
            </button>
          }
        />
      ) : null}

      {screen === "ready" && visible.length > 0 ? (
        <>
          <StateLegend states={visible.map((row) => states.get(key(row)) ?? "unknown")} />
          <div className="flex flex-col gap-2">
            {visible.map((row) => (
              <SynonymCard
                key={key(row)}
                row={row}
                collection={collection}
                state={states.get(key(row)) ?? "unknown"}
                linkBusy={linking === key(row)}
                onEdit={() =>
                  setDraft({
                    name: row.name,
                    kind: row.value?.root ? "oneway" : "both",
                    root: row.value?.root ?? "",
                    values: (row.value?.synonyms ?? []).join("\n"),
                    locale: row.value?.locale ?? "ru",
                    symbols: (row.value?.symbols_to_index ?? []).join(", "),
                    set: externalSet(row, collection),
                    isNew: false,
                  })
                }
                onDelete={() => void onDelete(row)}
                onToggleLink={(set, linked) => void onToggleLink(row, set, linked)}
              />
            ))}
          </div>
        </>
      ) : null}

      <SynonymEditor
        draft={draft}
        collection={collection}
        onClose={() => setDraft(null)}
        onSaved={(wasNew) => {
          setDraft(null);
          toast(wasNew ? "Синоним добавлен" : "Синоним обновлён");
          void load(collection);
        }}
        onPartial={(message) => {
          setDraft(null);
          setReport({ ok: false, title: "Сохранено только в базе", text: message });
          void load(collection);
        }}
      />

      <SyncSheet
        open={syncOpen}
        onClose={() => setSyncOpen(false)}
        title="Синхронизировать синонимы"
        what="Наборы"
        scope={`Коллекция: ${typesenseCollectionLabel(collection)}`}
        onSync={(direction, deleteMissing) =>
          syncSynonyms(collection, direction, deleteMissing)
        }
        onDone={onSyncDone}
        onFail={(message) => toast(message, "error")}
      />
    </AdminPage>
  );
}

function SynonymCard({
  row,
  collection,
  state,
  linkBusy,
  onEdit,
  onDelete,
  onToggleLink,
}: {
  row: SynonymRow;
  collection: string;
  state: SyncState;
  linkBusy: boolean;
  onEdit: () => void;
  onDelete: () => void;
  onToggleLink: (set: string, linked: boolean) => void;
}) {
  const oneWay = Boolean(row.value?.root);
  const shared = externalSet(row, collection);
  const linked = (row.linked_collections ?? []).includes(collection);
  const symbols = row.value?.symbols_to_index ?? [];

  return (
    <article className="rounded-xl border border-neutral-border bg-white p-4 shadow-sm">
      <div className="flex items-start gap-3">
        <span
          className={`flex size-10 shrink-0 items-center justify-center rounded-xl ${
            oneWay ? "bg-indigo-50 text-indigo-600" : "bg-blue-50 text-primary"
          }`}
        >
          <Icon name={oneWay ? "arrow_forward" : "swap_horiz"} className="text-[21px]" />
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="break-all font-mono text-sm font-bold text-neutral-text">{row.name}</h2>
            <StateChip state={state} />
            <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-semibold text-gray-600">
              {oneWay ? "Односторонний" : "Двунаправленный"}
            </span>
            {shared ? (
              <span
                title={
                  (row.linked_collections ?? []).length
                    ? `Привязан к: ${row.linked_collections.join(", ")}`
                    : "Не привязан ни к одной коллекции"
                }
                className="rounded-full bg-violet-50 px-2 py-0.5 font-mono text-[10px] text-violet-600"
              >
                {shared}
              </span>
            ) : null}
          </div>

          {oneWay ? (
            <p className="mt-2 text-xs text-neutral-text-secondary">
              Всё сводится к слову:{" "}
              <span className="rounded-md bg-indigo-50 px-2 py-1 font-semibold text-indigo-700">
                {row.value.root}
              </span>
            </p>
          ) : null}

          <div className="mt-2 flex flex-wrap gap-1.5">
            {(row.value?.synonyms ?? []).map((word) => (
              <span
                key={word}
                className="rounded-md border border-neutral-border bg-gray-50 px-2 py-1 text-xs text-neutral-text"
              >
                {word}
              </span>
            ))}
          </div>

          {row.value?.locale || symbols.length ? (
            <p className="mt-2 text-[11px] text-gray-400">
              {row.value?.locale ? `Язык: ${row.value.locale}` : ""}
              {row.value?.locale && symbols.length ? " · " : ""}
              {symbols.length ? `Значимые символы: ${symbols.join(", ")}` : ""}
            </p>
          ) : null}
        </div>

        <RowActions
          title={row.name}
          actions={[
            ...(shared
              ? [
                  {
                    key: "link",
                    label: linked ? "Отвязать от коллекции" : "Привязать к коллекции",
                    icon: (linked ? "link_off" : "link") as "link" | "link_off",
                    disabled: linkBusy,
                    run: () => onToggleLink(shared, linked),
                  },
                ]
              : []),
            { key: "edit", label: "Изменить", icon: "edit", run: onEdit },
            { key: "delete", label: "Удалить", icon: "delete", danger: true, run: onDelete },
          ]}
        >
        <div className="flex shrink-0 flex-wrap justify-end gap-1">
          {shared ? (
            <button
              type="button"
              disabled={linkBusy}
              onClick={() => onToggleLink(shared, linked)}
              title={
                linked
                  ? "Отвязать набор от выбранной коллекции"
                  : "Привязать набор к выбранной коллекции"
              }
              className={`inline-flex h-9 items-center gap-1 rounded-lg border px-2 text-xs font-semibold transition-colors disabled:opacity-40 ${
                linked
                  ? "border-amber-200 text-amber-600 hover:bg-amber-50"
                  : "border-violet-200 text-violet-600 hover:bg-violet-50"
              }`}
            >
              <Icon name={linked ? "link_off" : "link"} className="text-[17px]" />
              {linked ? "Отвязать" : "Привязать"}
            </button>
          ) : null}
          <IconButton icon="edit" label={`Редактировать ${row.name}`} onClick={onEdit} />
          <IconButton
            icon="delete"
            label={`Удалить ${row.name}`}
            tone="danger"
            onClick={onDelete}
          />
        </div>
        </RowActions>
      </div>
    </article>
  );
}

/**
 * Правка набора синонимов.
 *
 * Требования к содержимому здесь не косметика, они повторяют то, что сервер
 * проверяет моделью: двунаправленному набору нужно минимум два слова (одно
 * слово равнозначно самому себе, и Typesense такую запись не принимает), а
 * одностороннему нужен корень. Спросить об этом до похода на сервер дешевле:
 * человек видит ответ сразу и не теряет набранное.
 */
function SynonymEditor({
  draft,
  collection,
  onClose,
  onSaved,
  onPartial,
}: {
  draft: Draft | null;
  collection: string;
  onClose: () => void;
  onSaved: (wasNew: boolean) => void;
  onPartial: (message: string) => void;
}) {
  const [form, setForm] = useState<Draft>(NEW_DRAFT);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);

  const textareaRef = useAutoGrow(form.values);

  useEffect(() => {
    if (!draft) return;
    setForm(draft);
    setProblem("");
    setBusy(false);
  }, [draft]);

  const patch = (next: Partial<Draft>) => setForm((prev) => ({ ...prev, ...next }));

  const words = useMemo(
    () =>
      form.values
        .split(/\r?\n/)
        .map((value) => value.trim())
        .filter(Boolean),
    [form.values],
  );

  const submit = async () => {
    const name = form.name.trim();
    const root = form.root.trim();
    const oneWay = form.kind === "oneway";

    if (!name) {
      setProblem("Укажите имя набора.");
      return;
    }
    if (oneWay && !root) {
      setProblem("Укажите слово, к которому всё сводится.");
      return;
    }
    if (oneWay && words.length < 1) {
      setProblem("Добавьте хотя бы одно слово.");
      return;
    }
    if (!oneWay && words.length < 2) {
      setProblem("Добавьте минимум два равнозначных слова.");
      return;
    }
    const lowered = words.map((value) => value.toLocaleLowerCase("ru"));
    if (new Set(lowered).size !== lowered.length) {
      setProblem("Слова не должны повторяться.");
      return;
    }

    const symbols = form.symbols
      .split(",")
      .map((value) => value.trim())
      .filter(Boolean);
    const locale = form.locale.trim();

    setBusy(true);
    try {
      await saveSynonym(
        collection,
        name,
        {
          synonyms: words,
          ...(oneWay ? { root } : {}),
          ...(locale ? { locale } : {}),
          ...(symbols.length ? { symbols_to_index: symbols } : {}),
        },
        form.set,
      );
      onSaved(form.isNew);
    } catch (caught) {
      const status = (caught as { status?: number })?.status;
      const message = caught instanceof Error ? caught.message : "Не удалось сохранить синоним.";
      if (status === 502) {
        onPartial(`Typesense не принял набор: ${message} Запустите синхронизацию из базы.`);
        return;
      }
      setProblem(message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <BottomSheet
      open={draft !== null}
      onClose={onClose}
      dismissible={!busy}
      wide
      title={form.isNew ? "Добавить синоним" : "Редактировать синоним"}
      subtitle={
        form.set
          ? `Общий набор: ${form.set}`
          : `Коллекция: ${typesenseCollectionLabel(collection)}`
      }
      footer={
        <div className="flex gap-2.5">
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="h-11 flex-1 rounded-lg border border-neutral-border text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50 disabled:opacity-40"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={busy}
            className="h-11 flex-1 rounded-lg bg-primary text-sm font-bold text-white transition-colors hover:bg-primary-dark disabled:opacity-40"
          >
            {busy ? "Сохраняем" : "Сохранить"}
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-4 px-1 pb-2">
        <label className="block text-sm font-medium text-neutral-text">
          Имя набора
          <input
            value={form.name}
            onChange={(e) => patch({ name: e.target.value })}
            disabled={!form.isNew}
            maxLength={120}
            placeholder="например: sofa"
            className="mt-1.5 block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 font-mono text-sm text-neutral-text transition-colors focus:bg-white focus:ring-2 focus:ring-primary disabled:opacity-60"
          />
        </label>
        <p className="-mt-2 text-xs text-neutral-text-secondary">
          Имя это ключ записи. После создания оно не меняется.
        </p>

        <fieldset>
          <legend className="text-sm font-bold text-neutral-text">Вид набора</legend>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            <KindOption
              checked={form.kind === "both"}
              onSelect={() => patch({ kind: "both" })}
              title="Двунаправленный"
              text="Слова равнозначны в обе стороны."
            />
            <KindOption
              checked={form.kind === "oneway"}
              onSelect={() => patch({ kind: "oneway" })}
              title="Односторонний"
              text="Все слова сводятся к одному, обратно нет."
            />
          </div>
        </fieldset>

        {form.kind === "oneway" ? (
          <label className="block text-sm font-medium text-neutral-text">
            Слово, к которому всё сводится
            <input
              value={form.root}
              onChange={(e) => patch({ root: e.target.value })}
              placeholder="например: диван"
              className="mt-1.5 block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 text-sm text-neutral-text transition-colors focus:bg-white focus:ring-2 focus:ring-primary"
            />
          </label>
        ) : null}

        <label className="block text-sm font-medium text-neutral-text">
          Равнозначные слова
          <textarea
            ref={textareaRef}
            value={form.values}
            onChange={(e) => patch({ values: e.target.value })}
            rows={5}
            placeholder={"софа\nтахта\nкушетка"}
            className="mt-1.5 block w-full resize-none rounded-lg border-none bg-[#f0f2f4] px-4 py-3 text-sm text-neutral-text transition-colors focus:bg-white focus:ring-2 focus:ring-primary"
          />
        </label>
        <div className="-mt-2 flex items-center justify-between gap-3 text-xs text-neutral-text-secondary">
          <span>Каждое слово с новой строки.</span>
          <span>{plural(words.length, "слово", "слова", "слов")}</span>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block text-sm font-medium text-neutral-text">
            Язык
            <input
              value={form.locale}
              onChange={(e) => patch({ locale: e.target.value })}
              placeholder="ru"
              className="mt-1.5 block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 text-sm text-neutral-text transition-colors focus:bg-white focus:ring-2 focus:ring-primary"
            />
          </label>
          <label className="block text-sm font-medium text-neutral-text">
            Значимые символы
            <input
              value={form.symbols}
              onChange={(e) => patch({ symbols: e.target.value })}
              placeholder="+, #, &"
              className="mt-1.5 block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 text-sm text-neutral-text transition-colors focus:bg-white focus:ring-2 focus:ring-primary"
            />
          </label>
        </div>
        <p className="-mt-2 text-xs text-neutral-text-secondary">
          Значимые символы перечисляются через запятую. Обычно это поле пустое.
        </p>

        {problem ? (
          <p className="flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2.5 text-sm text-red-700">
            <Icon name="error" className="mt-0.5 shrink-0 text-[18px]" />
            <span>{problem}</span>
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );
}

function KindOption({
  checked,
  onSelect,
  title,
  text,
}: {
  checked: boolean;
  onSelect: () => void;
  title: string;
  text: string;
}) {
  return (
    <label
      className={`flex cursor-pointer gap-3 rounded-xl border p-3.5 transition-colors ${
        checked ? "border-primary bg-blue-50/60" : "border-neutral-border"
      }`}
    >
      <input
        type="radio"
        name="synonym-kind"
        checked={checked}
        onChange={onSelect}
        className="mt-0.5 size-4 shrink-0 border-gray-300 text-primary focus:ring-primary"
      />
      <span>
        <b className="block text-sm text-neutral-text">{title}</b>
        <span className="text-xs text-neutral-text-secondary">{text}</span>
      </span>
    </label>
  );
}
