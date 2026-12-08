"use client";

import { Tabs } from "@/components/admin/Tabs";
import { useCallback, useEffect, useMemo, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import { num, plural } from "@/lib/format";
import {
  deleteStopwords,
  fetchStopwords,
  saveStopwords,
  STOPWORD_LOCALES,
  syncState,
  syncStopwords,
  type StopwordSet,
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
 * Наборы стоп-слов.
 *
 * Список просится с обеих сторон сразу и сужается здесь: иначе «в Typesense
 * записи нет» и «мы туда не смотрели» слились бы в один ярлык. Ровно это делал
 * старый скрипт, приводя `null` к `false`.
 *
 * Про сравнение значений важно помнить одно: база держит исходную кириллицу, а
 * Typesense токенизированную форму, и «и» лежит там как `i`. Сравнение на
 * сервере эту разницу учитывает, поэтому «Значения разные» здесь означает
 * настоящее расхождение, а не разницу написания.
 */

type Screen = "loading" | "ready" | "error";
type SourceFilter = "all" | "db" | "typesense";

const SOURCE_TABS: { value: SourceFilter; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "db", label: "В базе" },
  { value: "typesense", label: "В Typesense" },
];

const CHIP_LIMIT = 12;

type Draft = { name: string; words: string; locale: string; isNew: boolean };

export function StopwordsClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [rows, setRows] = useState<StopwordSet[]>([]);
  const [screen, setScreen] = useState<Screen>("loading");
  const [error, setError] = useState("");

  const [query, setQuery] = useState("");
  const [source, setSource] = useState<SourceFilter>("all");
  const [status, setStatus] = useState<SyncState | "all">("all");

  const [draft, setDraft] = useState<Draft | null>(null);
  const [syncOpen, setSyncOpen] = useState(false);
  const [report, setReport] = useState<{ ok: boolean; title: string; text: string } | null>(null);

  const load = useCallback(async () => {
    setScreen("loading");
    try {
      setRows(await fetchStopwords());
      setScreen("ready");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Не удалось загрузить стоп-слова.");
      setScreen("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const states = useMemo(() => new Map(rows.map((row) => [row.id, syncState(row)])), [rows]);

  const visible = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase("ru");
    return rows.filter((row) => {
      if (source === "db" && !row.in_db) return false;
      if (source === "typesense" && row.in_typesense !== true) return false;
      if (status !== "all" && states.get(row.id) !== status) return false;
      if (!needle) return true;
      return [row.id, ...row.stopwords].join(" ").toLocaleLowerCase("ru").includes(needle);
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

  const resetFilters = () => {
    setQuery("");
    setSource("all");
    setStatus("all");
  };

  const openNew = () => setDraft({ name: "", words: "", locale: "ru", isNew: true });

  const onDelete = async (row: StopwordSet) => {
    const ok = await confirm({
      title: "Удалить набор?",
      message: `Набор ${row.id} пропадёт из базы и из Typesense. Слова из него снова начнут участвовать в поиске. Восстановить набор можно будет только набрав слова заново.`,
      confirmLabel: "Удалить",
      danger: true,
      icon: "delete",
    });
    if (!ok) return;
    try {
      await deleteStopwords(row.id);
      setRows((prev) => prev.filter((item) => item.id !== row.id));
      toast("Набор удалён");
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Не удалось удалить набор.", "error");
    }
  };

  const onSyncDone = (result: SyncReport, direction: SyncSource) => {
    setReport({
      ok: result.total_errors === 0,
      title: direction === "db" ? "Typesense обновлён из базы" : "База обновлена из Typesense",
      text: syncReportText(result),
    });
    void load();
  };

  return (
    <AdminPage
      title="Стоп-слова поиска"
      description="Слова, которые поиск выбрасывает из запроса. Хранятся в базе и уезжают в Typesense."
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <GhostButton icon="sync" onClick={() => setSyncOpen(true)}>
            Синхронизировать
          </GhostButton>
          <PrimaryButton icon="add" onClick={openNew}>
            Добавить набор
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
          <SearchField
            value={query}
            onChange={setQuery}
            label="Поиск по наборам и словам"
            placeholder="Например: ru_search_stopwords"
          />
          <ListFilters
            count={source === "all" ? 0 : 1}
            onReset={() => setSource("all")}
            aside={
              <div className="flex items-center gap-3 xl:ml-auto">
                <p className="text-xs text-neutral-text-secondary" aria-live="polite">
                  {plural(visible.length, "набор", "набора", "наборов")}
                </p>
                <IconButton icon="refresh" label="Обновить список" onClick={() => void load()} />
              </div>
            }
          >
            <ToolbarField label="Где лежит">
              <Tabs
                value={source}
                options={SOURCE_TABS}
                onChange={setSource}
                ariaLabel="Где лежит набор"
              />
            </ToolbarField>
          </ListFilters>
        </div>

        <div className="border-t border-neutral-border/70 pt-3">
          <StateCounters counts={counters} value={status} onChange={setStatus} />
        </div>

        <p className="flex items-start gap-2 border-t border-neutral-border/70 pt-3 text-xs leading-relaxed text-neutral-text-secondary">
          <Icon name="info" className="mt-0.5 shrink-0 text-[16px] text-primary" />
          <span>
            База хранит исходную кириллицу, Typesense хранит разобранную форму: «и» лежит там
            как «i». Сравнение эту разницу учитывает.
          </span>
        </p>
      </Toolbar>

      {screen === "loading" ? <Skeleton /> : null}

      {screen === "error" ? (
        <ErrorBlock
          title="Не удалось загрузить стоп-слова"
          message={error}
          onRetry={() => void load()}
        />
      ) : null}

      {screen === "ready" && rows.length === 0 ? (
        <EmptyBlock
          icon="block"
          title="Наборов пока нет"
          text="Создайте набор или заберите готовый из Typesense синхронизацией."
          action={
            <PrimaryButton icon="add" onClick={openNew}>
              Добавить набор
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
          <StateLegend states={visible.map((row) => states.get(row.id) ?? "unknown")} />
          <div className="flex flex-col gap-2">
            {visible.map((row) => (
              <StopwordCard
                key={row.id}
                row={row}
                state={states.get(row.id) ?? "unknown"}
                onEdit={() =>
                  setDraft({
                    name: row.id,
                    words: row.stopwords.join("\n"),
                    locale: row.locale ?? "",
                    isNew: false,
                  })
                }
                onDelete={() => void onDelete(row)}
              />
            ))}
          </div>
        </>
      ) : null}

      <StopwordEditor
        draft={draft}
        onClose={() => setDraft(null)}
        onSaved={(wasNew) => {
          setDraft(null);
          toast(wasNew ? "Набор добавлен" : "Набор обновлён");
          // Перечитываем список целиком: в ответе на сохранение приходит запись
          // из базы, а полей сравнения с Typesense в нём нет. Вставленная как
          // есть, она получила бы ярлык «не сверяли» сразу после записи в обе
          // стороны.
          void load();
        }}
        onPartial={(message) => {
          setDraft(null);
          setReport({ ok: false, title: "Сохранено только в базе", text: message });
          void load();
        }}
      />

      <SyncSheet
        open={syncOpen}
        onClose={() => setSyncOpen(false)}
        title="Синхронизировать стоп-слова"
        what="Наборы"
        onSync={syncStopwords}
        onDone={onSyncDone}
        onFail={(message) => toast(message, "error")}
      />
    </AdminPage>
  );
}

function StopwordCard({
  row,
  state,
  onEdit,
  onDelete,
}: {
  row: StopwordSet;
  state: SyncState;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const shown = row.stopwords.slice(0, CHIP_LIMIT);
  const rest = row.stopwords.length - shown.length;

  return (
    <article className="rounded-xl border border-neutral-border bg-white p-4 shadow-sm">
      <div className="flex items-start gap-3">
        <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Icon name="block" className="text-[21px]" />
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="break-all font-mono text-sm font-bold text-neutral-text">{row.id}</h2>
            <StateChip state={state} />
            <span className="rounded-full border border-neutral-border px-2 py-0.5 text-[11px] font-semibold text-neutral-text-secondary">
              {row.locale ? row.locale : "язык определяется сам"}
            </span>
            <span className="text-xs text-gray-400">
              {plural(row.stopwords.length, "слово", "слова", "слов")}
            </span>
          </div>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {shown.map((word) => (
              <span
                key={word}
                className="rounded-md bg-[#f0f2f4] px-2 py-1 text-xs text-neutral-text"
              >
                {word}
              </span>
            ))}
            {rest > 0 ? (
              <span className="px-1 py-1 text-xs font-semibold text-gray-400">
                и ещё {num(rest)}
              </span>
            ) : null}
          </div>
        </div>

        <RowActions
          title={row.id}
          actions={[
            { key: "edit", label: "Изменить", icon: "edit", run: onEdit },
            { key: "delete", label: "Удалить", icon: "delete", danger: true, run: onDelete },
          ]}
        >
          <div className="flex shrink-0 gap-1">
            <IconButton icon="edit" label={`Редактировать ${row.id}`} onClick={onEdit} />
            <IconButton icon="delete" label={`Удалить ${row.id}`} tone="danger" onClick={onDelete} />
          </div>
        </RowActions>
      </div>
    </article>
  );
}

/**
 * Правка набора.
 *
 * Слова разбираются по строкам, а не по запятым: запятая бывает внутри слова, а
 * перевод строки нет. Повторы сервер отбивает валидацией, но спросить об этом
 * лучше здесь: ответ приходит после похода на сервер, а ошибка видна сразу.
 *
 * 502 означает «в базу записали, Typesense не принял». Форма в этом случае
 * закрывается: правка уже сохранена, и держать человека над ней значило бы
 * предлагать сохранить второй раз то, что сохранено.
 */
function StopwordEditor({
  draft,
  onClose,
  onSaved,
  onPartial,
}: {
  draft: Draft | null;
  onClose: () => void;
  onSaved: (wasNew: boolean) => void;
  onPartial: (message: string) => void;
}) {
  const [name, setName] = useState("");
  const [words, setWords] = useState("");
  const [locale, setLocale] = useState("ru");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);

  const textareaRef = useAutoGrow(words);

  useEffect(() => {
    if (!draft) return;
    setName(draft.name);
    setWords(draft.words);
    setLocale(draft.locale);
    setProblem("");
    setBusy(false);
  }, [draft]);

  const list = useMemo(
    () =>
      words
        .split(/\r?\n/)
        .map((value) => value.trim())
        .filter(Boolean),
    [words],
  );

  const submit = async () => {
    const trimmed = name.trim();
    if (!trimmed) {
      setProblem("Укажите имя набора.");
      return;
    }
    if (list.length === 0) {
      setProblem("Добавьте хотя бы одно слово.");
      return;
    }
    const lowered = list.map((value) => value.toLocaleLowerCase("ru"));
    if (new Set(lowered).size !== lowered.length) {
      setProblem("Слова в наборе не должны повторяться.");
      return;
    }
    setBusy(true);
    try {
      await saveStopwords(trimmed, list, locale);
      onSaved(draft?.isNew ?? false);
    } catch (caught) {
      const status = (caught as { status?: number })?.status;
      const message = caught instanceof Error ? caught.message : "Не удалось сохранить набор.";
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
      title={draft?.isNew ? "Добавить набор" : "Редактировать набор"}
      subtitle="Сначала запись ложится в базу, затем уезжает в Typesense"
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
            value={name}
            onChange={(e) => setName(e.target.value)}
            disabled={!draft?.isNew}
            maxLength={120}
            placeholder="например: ru_search_stopwords"
            className="mt-1.5 block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 font-mono text-sm text-neutral-text transition-colors focus:bg-white focus:ring-2 focus:ring-primary disabled:opacity-60"
          />
        </label>
        <p className="-mt-2 text-xs text-neutral-text-secondary">
          {draft?.isNew
            ? "Имя это ключ записи. После создания оно не меняется."
            : "Имя это ключ записи, поэтому оно только на чтение."}
        </p>

        <label className="block text-sm font-medium text-neutral-text">
          Стоп-слова
          <textarea
            ref={textareaRef}
            value={words}
            onChange={(e) => setWords(e.target.value)}
            rows={8}
            placeholder={"и\nв\nна\nдля"}
            className="mt-1.5 block w-full resize-none rounded-lg border-none bg-[#f0f2f4] px-4 py-3 text-sm text-neutral-text transition-colors focus:bg-white focus:ring-2 focus:ring-primary"
          />
        </label>
        <div className="-mt-2 flex items-center justify-between gap-3 text-xs text-neutral-text-secondary">
          <span>Каждое слово с новой строки.</span>
          <span>{plural(list.length, "слово", "слова", "слов")}</span>
        </div>

        <label className="block text-sm font-medium text-neutral-text">
          Язык
          <select
            value={locale}
            onChange={(e) => setLocale(e.target.value)}
            className="mt-1.5 block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 text-sm text-neutral-text transition-colors focus:bg-white focus:ring-2 focus:ring-primary"
          >
            {STOPWORD_LOCALES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <p className="-mt-2 text-xs text-neutral-text-secondary">
          Для русских слов выбирайте русский: от языка зависит, как Typesense разберёт слово на
          части.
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
