"use client";

import { Tabs } from "@/components/admin/Tabs";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { JsonEditor, JsonView, validateJson } from "@/components/ui/JsonView";
import { useToast } from "@/components/ui/Toast";
import { plural } from "@/lib/format";
import {
  deletePreset,
  fetchPresets,
  presetCollection,
  savePreset,
  syncPresets,
  syncState,
  typesenseCollectionLabel,
  type PresetRow,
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
 * Список пресетов поиска.
 *
 * Список всегда просится с обеих сторон сразу (`source=both`), а сужение по
 * стороне делается здесь. Так у каждой записи известны обе половины, и
 * состояние «в Typesense её нет» отличается от «мы туда не смотрели». Старый
 * скрипт перезапрашивал сервер на каждое нажатие вкладки и приводил ответ через
 * `Boolean(...)`: запись, которую никто не сверял, получала ярлык «только в БД»
 * или «значения расходятся» на ровном месте.
 *
 * Значение пресета правится сырым JSON, и это не лень: набор параметров
 * Typesense шире того, что мы валидируем, а форма с полями скрыла бы всё, чего
 * в ней не предусмотрели. Проверку схемы делает сервер, и его отказ мы
 * показываем дословно: он называет поле, которое не понравилось.
 */

type Screen = "loading" | "ready" | "error";
type SourceFilter = "all" | "db" | "typesense";
type PlatformFilter = "all" | "site" | "app";

const SOURCE_TABS: { value: SourceFilter; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "db", label: "В базе" },
  { value: "typesense", label: "В Typesense" },
];

/**
 * Пресеты сайта отличаются от пресетов приложения именем: сайтовые начинаются
 * на «site». Другого признака у них нет, ни в базе, ни в Typesense. Поэтому
 * умолчание здесь «Все»: в старом экране умолчанием был «сайт», и пресет с
 * непривычным именем пропадал из списка молча.
 */
const PLATFORM_TABS: { value: PlatformFilter; label: string }[] = [
  { value: "all", label: "Все" },
  { value: "site", label: "Сайт" },
  { value: "app", label: "Приложение" },
];

function isSitePreset(row: PresetRow): boolean {
  return row.name.toLowerCase().startsWith("site");
}

function previewOf(value: Record<string, unknown>): string {
  const text = JSON.stringify(value);
  return text.length > 110 ? `${text.slice(0, 110)}…` : text;
}

export function PresetsClient() {
  const toast = useToast();
  const confirm = useConfirm();

  const [rows, setRows] = useState<PresetRow[]>([]);
  const [screen, setScreen] = useState<Screen>("loading");
  const [error, setError] = useState("");

  const [query, setQuery] = useState("");
  const [source, setSource] = useState<SourceFilter>("all");
  const [platform, setPlatform] = useState<PlatformFilter>("all");
  const [status, setStatus] = useState<SyncState | "all">("all");
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const [editing, setEditing] = useState<{ name: string; json: string; isNew: boolean } | null>(
    null,
  );
  const [syncOpen, setSyncOpen] = useState(false);
  const [report, setReport] = useState<{ ok: boolean; title: string; text: string } | null>(null);

  const load = useCallback(async () => {
    setScreen("loading");
    try {
      setRows(await fetchPresets());
      setScreen("ready");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Не удалось загрузить пресеты.");
      setScreen("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const states = useMemo(() => new Map(rows.map((row) => [row.name, syncState(row)])), [rows]);

  const visible = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase("ru");
    return rows.filter((row) => {
      if (platform === "site" && !isSitePreset(row)) return false;
      if (platform === "app" && isSitePreset(row)) return false;
      if (source === "db" && !row.in_db) return false;
      if (source === "typesense" && row.in_typesense !== true) return false;
      if (status !== "all" && states.get(row.name) !== status) return false;
      return !needle || row.name.toLocaleLowerCase("ru").includes(needle);
    });
  }, [rows, query, source, platform, status, states]);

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

  const filtering = query.trim() !== "" || source !== "all" || platform !== "all" || status !== "all";

  const resetFilters = () => {
    setQuery("");
    setSource("all");
    setPlatform("all");
    setStatus("all");
  };

  const toggleExpanded = (name: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  const onDelete = async (row: PresetRow) => {
    const ok = await confirm({
      title: "Удалить пресет?",
      message: `Пресет ${row.name} пропадёт из базы и из Typesense. Поиск, который его называет, перестанет отвечать. Вернуть настройку можно будет только набрав её заново.`,
      confirmLabel: "Удалить",
      danger: true,
      icon: "delete",
    });
    if (!ok) return;
    try {
      await deletePreset(row.name);
      setRows((prev) => prev.filter((item) => item.name !== row.name));
      toast("Пресет удалён");
    } catch (caught) {
      toast(caught instanceof Error ? caught.message : "Не удалось удалить пресет.", "error");
    }
  };

  const onCopy = async (row: PresetRow) => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(row.value, null, 2));
      toast("JSON скопирован");
    } catch {
      toast("Не удалось скопировать.", "error");
    }
  };

  const onSyncDone = (result: SyncReport, direction: SyncSource) => {
    setReport({
      ok: result.total_errors === 0,
      title:
        direction === "db"
          ? "Typesense обновлён из базы"
          : "База обновлена из Typesense",
      text: syncReportText(result),
    });
    void load();
  };

  return (
    <AdminPage
      title="Пресеты поиска"
      description="Наборы параметров поиска с именами. Хранятся в базе и зеркалятся в Typesense."
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <GhostButton icon="sync" onClick={() => setSyncOpen(true)}>
            Синхронизировать
          </GhostButton>
          <PrimaryButton
            icon="add"
            onClick={() => setEditing({ name: "", json: "{\n  \n}", isNew: true })}
          >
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
          <SearchField
            value={query}
            onChange={setQuery}
            label="Поиск по имени пресета"
            placeholder="Например: site_products"
          />
          <ListFilters
            count={(source === "all" ? 0 : 1) + (platform === "all" ? 0 : 1)}
            onReset={() => {
              setSource("all");
              setPlatform("all");
            }}
            aside={
              <div className="flex items-center gap-3 xl:ml-auto">
                <p className="text-xs text-neutral-text-secondary" aria-live="polite">
                  {plural(visible.length, "пресет", "пресета", "пресетов")}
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
                ariaLabel="Где лежит пресет"
              />
            </ToolbarField>
            <ToolbarField label="Кто зовёт">
              <Tabs
                value={platform}
                options={PLATFORM_TABS}
                onChange={setPlatform}
                ariaLabel="Кто зовёт пресет"
              />
            </ToolbarField>
          </ListFilters>
        </div>

        <div className="border-t border-neutral-border/70 pt-3">
          <StateCounters counts={counters} value={status} onChange={setStatus} />
        </div>

        <p className="text-xs leading-relaxed text-neutral-text-secondary">
          Признак «Сайт» берётся из имени: сайтовые пресеты начинаются на «site». Другого
          признака у пресета нет.
        </p>
      </Toolbar>

      {screen === "loading" ? <Skeleton /> : null}

      {screen === "error" ? (
        <ErrorBlock title="Не удалось загрузить пресеты" message={error} onRetry={() => void load()} />
      ) : null}

      {screen === "ready" && rows.length === 0 ? (
        <EmptyBlock
          icon="tune"
          title="Пресетов пока нет"
          text="Создайте первый или заберите готовые из Typesense синхронизацией."
          action={
            <PrimaryButton
              icon="add"
              onClick={() => setEditing({ name: "", json: "{\n  \n}", isNew: true })}
            >
              Добавить пресет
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
          <StateLegend states={visible.map((row) => states.get(row.name) ?? "unknown")} />
          <div className="flex flex-col gap-2">
            {visible.map((row) => (
              <PresetCard
                key={row.name}
                row={row}
                state={states.get(row.name) ?? "unknown"}
                open={expanded.has(row.name)}
                onToggle={() => toggleExpanded(row.name)}
                onEdit={() =>
                  setEditing({
                    name: row.name,
                    json: JSON.stringify(row.value, null, 2),
                    isNew: false,
                  })
                }
                onDelete={() => void onDelete(row)}
                onCopy={() => void onCopy(row)}
              />
            ))}
          </div>
        </>
      ) : null}

      {filtering && screen === "ready" && visible.length > 0 ? (
        <button
          type="button"
          onClick={resetFilters}
          className="self-start text-sm font-bold text-primary hover:text-primary-dark"
        >
          Сбросить отбор
        </button>
      ) : null}

      <PresetEditor
        editing={editing}
        onClose={() => setEditing(null)}
        onSaved={(wasNew) => {
          setEditing(null);
          toast(wasNew ? "Пресет создан" : "Пресет обновлён");
          // Список перечитывается целиком, а не правится на месте: ответ на
          // сохранение приходит одной записью из базы, и полей сравнения с
          // Typesense в нём нет. Вставив её как есть, мы показали бы «не
          // сверяли» у записи, которую только что записали в обе стороны.
          void load();
        }}
        onPartial={(message) => {
          setEditing(null);
          setReport({ ok: false, title: "Сохранено только в базе", text: message });
          void load();
        }}
      />

      <SyncSheet
        open={syncOpen}
        onClose={() => setSyncOpen(false)}
        title="Синхронизировать пресеты"
        what="Пресеты"
        onSync={syncPresets}
        onDone={onSyncDone}
        onFail={(message) => toast(message, "error")}
      />
    </AdminPage>
  );
}

function PresetCard({
  row,
  state,
  open,
  onToggle,
  onEdit,
  onDelete,
  onCopy,
}: {
  row: PresetRow;
  state: SyncState;
  open: boolean;
  onToggle: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onCopy: () => void;
}) {
  const collection = presetCollection(row.value, row.name);

  return (
    <article className="overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm">
      <div className="flex items-center gap-3 p-4">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          aria-label={open ? "Свернуть JSON" : "Развернуть JSON"}
          className="flex size-10 shrink-0 items-center justify-center rounded-lg text-gray-400 transition-colors hover:bg-gray-100 hover:text-neutral-text md:size-8"
        >
          <Icon
            name="chevron_right"
            className={`text-[22px] transition-transform ${open ? "rotate-90" : ""}`}
          />
        </button>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="truncate font-mono text-sm font-bold text-neutral-text">{row.name}</h2>
            <StateChip state={state} />
            {collection ? (
              <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-semibold text-gray-600">
                {typesenseCollectionLabel(collection)}
              </span>
            ) : null}
          </div>
          <code className="mt-1 block truncate font-mono text-xs text-neutral-text-secondary">
            {previewOf(row.value)}
          </code>
        </div>

        <RowActions
          title={row.name}
          actions={[
            ...(collection
              ? [
                  {
                    key: "sandbox",
                    label: "Открыть в песочнице",
                    icon: "search" as const,
                    href: `/admin/typesense/search?preset=${encodeURIComponent(row.name)}`,
                  },
                ]
              : []),
            { key: "edit", label: "Изменить", icon: "edit", run: onEdit },
            { key: "delete", label: "Удалить", icon: "delete", danger: true, run: onDelete },
          ]}
        >
        <div className="flex shrink-0 items-center gap-1.5">
          {collection ? (
            <Link
              href={`/admin/typesense/search?preset=${encodeURIComponent(row.name)}`}
              title="Попробовать в песочнице"
              aria-label={`Попробовать пресет ${row.name} в песочнице`}
              className="hidden size-9 items-center justify-center rounded-lg border border-neutral-border text-gray-500 transition-colors hover:bg-gray-50 hover:text-primary sm:flex"
            >
              <Icon name="search" className="text-[18px]" />
            </Link>
          ) : null}
          <IconButton icon="edit" label="Редактировать" onClick={onEdit} />
          <IconButton icon="delete" label="Удалить" tone="danger" onClick={onDelete} />
        </div>
        </RowActions>
      </div>

      {open ? (
        <div className="border-t border-neutral-border/70 bg-[#f8fafc] px-4 py-3">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
              JSON пресета
            </span>
            <button
              type="button"
              onClick={onCopy}
              className="inline-flex h-10 items-center gap-1 rounded-md px-2 text-xs font-semibold text-gray-500 transition-colors hover:bg-gray-100 hover:text-neutral-text md:h-auto md:py-1"
            >
              <Icon name="content_copy" className="text-[15px]" />
              Копировать
            </button>
          </div>
          <JsonView value={row.value} />
        </div>
      ) : null}
    </article>
  );
}

/**
 * Правка значения пресета.
 *
 * Имя это ключ записи, поэтому у существующего пресета оно только на чтение:
 * правка имени была бы созданием второго пресета рядом, а не переименованием.
 *
 * 502 от сервера здесь особый случай, а не отказ: он означает «в базу записали,
 * а Typesense не принял». Оставить человека в форме с этим ответом было бы
 * враньём: правка уже лежит в базе. Поэтому форма закрывается, а на экране
 * остаётся полоса с просьбой синхронизировать.
 */
function PresetEditor({
  editing,
  onClose,
  onSaved,
  onPartial,
}: {
  editing: { name: string; json: string; isNew: boolean } | null;
  onClose: () => void;
  onSaved: (wasNew: boolean) => void;
  onPartial: (message: string) => void;
}) {
  const [name, setName] = useState("");
  const [json, setJson] = useState("");
  const [problem, setProblem] = useState<{ message: string; line: number | null } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!editing) return;
    setName(editing.name);
    setJson(editing.json);
    setProblem(null);
    setBusy(false);
  }, [editing]);

  const reformat = (compact: boolean) => {
    const parsed = validateJson(json);
    if (!parsed.ok) {
      setProblem({ message: parsed.message, line: parsed.line });
      return;
    }
    setJson(JSON.stringify(parsed.value, null, compact ? 0 : 2));
    setProblem(null);
  };

  const submit = async () => {
    const trimmed = name.trim();
    if (!trimmed) {
      setProblem({ message: "Укажите имя пресета.", line: null });
      return;
    }
    const parsed = validateJson(json);
    if (!parsed.ok) {
      setProblem({ message: parsed.message, line: parsed.line });
      return;
    }
    setBusy(true);
    try {
      await savePreset(trimmed, parsed.value);
      onSaved(editing?.isNew ?? false);
    } catch (caught) {
      const status = (caught as { status?: number })?.status;
      const message = caught instanceof Error ? caught.message : "Не удалось сохранить пресет.";
      if (status === 502) {
        onPartial(`Typesense не принял пресет: ${message} Запустите синхронизацию из базы.`);
        return;
      }
      setProblem({ message, line: null });
    } finally {
      setBusy(false);
    }
  };

  return (
    <BottomSheet
      open={editing !== null}
      onClose={onClose}
      dismissible={!busy}
      wide
      title={editing?.isNew ? "Добавить пресет" : "Редактировать пресет"}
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
          Имя пресета
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            disabled={!editing?.isNew}
            maxLength={120}
            placeholder="например: site_products_default"
            className="mt-1.5 block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-2.5 font-mono text-sm text-neutral-text transition-colors focus:bg-white focus:ring-2 focus:ring-primary disabled:opacity-60"
          />
        </label>
        <p className="-mt-2 text-xs text-neutral-text-secondary">
          {editing?.isNew
            ? "Этим именем пресет зовут сайт и приложение. После создания имя не меняется."
            : "Имя это ключ записи, поэтому оно только на чтение."}
        </p>

        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <span className="text-sm font-medium text-neutral-text">Значение пресета</span>
            <span className="flex gap-1">
              <button
                type="button"
                onClick={() => reformat(false)}
                className="h-10 rounded-md px-2 text-xs font-semibold text-gray-500 transition-colors hover:bg-gray-100 hover:text-neutral-text md:h-auto md:py-1"
              >
                Разложить
              </button>
              <button
                type="button"
                onClick={() => reformat(true)}
                className="h-10 rounded-md px-2 text-xs font-semibold text-gray-500 transition-colors hover:bg-gray-100 hover:text-neutral-text md:h-auto md:py-1"
              >
                Сжать
              </button>
            </span>
          </div>
          <JsonEditor
            value={json}
            onChange={(next) => {
              setJson(next);
              setProblem(null);
            }}
            placeholder={'{\n  "collection": "products",\n  "query_by": "name,search_text"\n}'}
            minHeight={280}
            errorLine={problem?.line ?? null}
            invalid={problem !== null}
          />
          <p className="mt-1.5 text-xs text-neutral-text-secondary">
            Поле collection обязательно: Typesense не знает, где искать, без него. Поля из
            query_by и facet_by сервер сверяет со схемой коллекции.
          </p>
        </div>

        {problem ? (
          <p className="flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2.5 text-sm text-red-700">
            <Icon name="error" className="mt-0.5 shrink-0 text-[18px]" />
            <span>
              {problem.line !== null ? `Строка ${problem.line}: ` : ""}
              {problem.message}
            </span>
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );
}
