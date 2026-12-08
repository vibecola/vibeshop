"use client";

import { useMemo, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons/Icon";
import { useToast } from "@/components/ui/Toast";
import {
  formatDate,
  formatNumber,
  pluralize,
  type ImportJob,
  type ParseIssueRow,
  type ParseReasonRow,
} from "@/lib/catalog-import";
import { codeAdvice, codeLabel } from "@/lib/import-codes";

import { DraftsNote, draftsTotal } from "./ImportNotes";

/**
 * Что не загрузилось — разбор одного импорта (NEC-542).
 *
 * Прежний экран показывал «N ошибок» и на этом заканчивал разговор. Компания
 * не знала ни своя это вина или наша, ни что делать дальше, а между тем
 * построчная диагностика лежала в `jobs.stats` с первого дня — просто не
 * доезжала до единственного, кто может её починить: до владельца каталога и
 * его поставщика.
 *
 * Три исхода разведены намеренно, потому что чинятся они разными людьми:
 *
 *   строка не разобралась  → правит поставщик у себя в выгрузке;
 *   товар не записался     → правит поставщик, но уже по нашим требованиям;
 *   ждёт категории         → НЕ ОШИБКА, это наш вопрос к компании.
 *
 * Свалив их в одно число, экран заставляет искать поломку там, где её нет:
 * четыре товара, ждущие полки, выглядят как четыре сбоя импорта.
 *
 * Сначала причины с числами, товары — по клику. При 144 ошибках плоский
 * список бесполезен: он не отвечает на вопрос «что чинить», а перечисляет
 * одно и то же 144 раза.
 */
export function IssuesReport({
  job,
  mappingHref,
  productsHref,
  onClose,
}: {
  job: ImportJob;
  /** Куда ведёт третий исход: очередь категорий своей области. */
  mappingHref: string;
  /** Кабинет товаров, вкладка «Ждут категории» (`?status=uncategorized`). */
  productsHref: string;
  onClose: () => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const [showAllProducts, setShowAllProducts] = useState(false);

  const stats = job.stats;
  const all = reasonsOf(stats);
  // Причина, по которой товар всё-таки приехал, — не отказ, и стоять среди
  // отказов красным она не должна: под ней компания искала бы пропавшие
  // товары, которых на витрине нет только потому, что их там нет.
  const reasons = all.filter((reason) => !isWarning(stats, reason.code));
  const warnings = all.filter((reason) => isWarning(stats, reason.code));
  const pending = stats?.categoryIssues?.length ?? 0;
  const products = stats?.productIssues ?? [];
  const drafts = draftsTotal(stats?.drafts);

  return (
    <BottomSheet
      open
      onClose={onClose}
      title="Что не загрузилось"
      subtitle={`Импорт ${formatDate(job.finished_at)}`}
    >
      {open ? (
        <ReasonDetail
          job={job}
          code={open}
          onBack={() => setOpen(null)}
        />
      ) : (
        <div className="flex flex-col gap-3">
          <Counters job={job} />

          {reasons.map((reason) => (
            <button
              key={reason.code + reason.reason}
              type="button"
              onClick={() => setOpen(reason.code)}
              className="flex w-full items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-left"
            >
              <Icon name="error" className="mt-0.5 shrink-0 text-xl text-rose-700" />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-bold text-neutral-text">
                  {formatNumber(reason.count)}{" "}
                  {pluralize(reason.count, ["товар", "товара", "товаров"])}:{" "}
                  {reasonTitle(reason)}
                </span>
                <span className="mt-0.5 block text-[13px] text-neutral-text-secondary">
                  {reason.code === LEGACY_CODE
                    ? "Импорт прошёл до того, как мы научились называть причину. Строки сохранились: посмотреть, какие."
                    : "Эти товары на витрину не попали. Посмотреть, какие именно."}
                </span>
              </span>
              <Icon name="chevron_right" className="shrink-0 text-xl text-neutral-text-secondary" />
            </button>
          ))}

          {warnings.map((reason) => (
            <button
              key={reason.code + reason.reason}
              type="button"
              onClick={() => setOpen(reason.code)}
              className="flex w-full items-start gap-3 rounded-xl border border-neutral-border bg-gray-50 p-3 text-left"
            >
              <Icon name="info" className="mt-0.5 shrink-0 text-xl text-neutral-text-secondary" />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-bold text-neutral-text">
                  {formatNumber(reason.count)}{" "}
                  {pluralize(reason.count, ["товар", "товара", "товаров"])}:{" "}
                  {reasonTitle(reason)}
                </span>
                <span className="mt-0.5 block text-[13px] text-neutral-text-secondary">
                  Эти товары на витрине есть. Мы не прочитали у них одно из полей.
                </span>
              </span>
              <Icon name="chevron_right" className="shrink-0 text-xl text-neutral-text-secondary" />
            </button>
          ))}

          {products.length > 0 ? (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-3">
              <div className="flex items-start gap-3">
                <Icon name="block" className="mt-0.5 shrink-0 text-xl text-amber-700" />
                <div className="min-w-0">
                  <div className="text-sm font-bold text-neutral-text">
                    {formatNumber(products.length)}{" "}
                    {pluralize(products.length, ["товар", "товара", "товаров"])} не
                    записались в каталог
                  </div>
                  <p className="mt-0.5 text-[13px] text-neutral-text-secondary">
                    Мы их прочитали, но каталог не принял: обычно нет названия или
                    повторяется артикул.
                  </p>
                  <ul className="mt-2 flex flex-col gap-1">
                    {products.slice(0, showAllProducts ? products.length : 10).map(
                      (item, index) => (
                        <li key={`${item.sku ?? index}`} className="text-[13px]">
                          <code className="font-mono">{item.sku || "без артикула"}</code>
                          <span className="text-neutral-text-secondary">
                            {" "}
                            — {(item.errors ?? []).join("; ") || "причина не указана"}
                          </span>
                        </li>
                      ),
                    )}
                  </ul>
                  {/* Десять строк из сорока — это не список, а обещание списка.
                      Остальные тридцать компания искала бы у себя вслепую. */}
                  <div className="mt-2 flex flex-wrap gap-3">
                    {products.length > 10 && !showAllProducts ? (
                      <button
                        type="button"
                        onClick={() => setShowAllProducts(true)}
                        className="text-sm font-bold text-primary"
                      >
                        Показать все {formatNumber(products.length)}
                      </button>
                    ) : null}
                    <button
                      type="button"
                      onClick={() =>
                        downloadCsv(
                          "Артикул;Что не так",
                          products.map(
                            (item) =>
                              `${csvCell(item.sku || "")};${csvCell(
                                (item.errors ?? []).join("; "),
                              )}`,
                          ),
                          "не-записались",
                        )
                      }
                      className="text-sm font-bold text-primary"
                    >
                      Скачать файлом
                    </button>
                  </div>
                </div>
              </div>
            </div>
          ) : null}

          {pending > 0 ? (
            <div className="flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50 p-3">
              <Icon name="category" className="mt-0.5 shrink-0 text-xl text-primary" />
              <div className="min-w-0">
                <div className="text-sm font-bold text-neutral-text">
                  {formatNumber(stats?.categoryIssues.length ?? 0)}{" "}
                  {pluralize(pending, ["категория ждёт", "категории ждут", "категорий ждут"])}{" "}
                  сопоставления
                  {/* Число папок без числа товаров не отвечает на вопрос
                      «сколько я недополучил»: одна папка бывает на четыре
                      товара, а бывает на восемьсот. */}
                  {stats?.pendingCategory
                    ? `, в ${pluralize(pending, ["ней", "них", "них"])} ${formatNumber(stats.pendingCategory)} ${pluralize(stats.pendingCategory, ["товар", "товара", "товаров"])}`
                    : ""}
                </div>
                {/* Формулировка важна: это единственный пункт отчёта, который
                    чиним не мы и не поставщик, а сама компания, и выглядеть
                    сбоем он не должен. */}
                <p className="mt-0.5 text-[13px] text-neutral-text-secondary">
                  Это не ошибка. Товары уже в каталоге, но покупатели их не видят:
                  выберите категорию для папки из выгрузки — и все её товары, кроме
                  черновиков, выйдут на витрину.
                </p>
                <div className="mt-2 flex flex-wrap gap-3">
                  <a
                    href={mappingHref}
                    className="inline-flex items-center gap-1 text-sm font-bold text-primary"
                  >
                    Выбрать категории для папок
                    <Icon name="arrow_forward" className="text-base" />
                  </a>
                  <a
                    href={`${productsHref}?status=uncategorized`}
                    className="inline-flex items-center gap-1 text-sm font-bold text-primary"
                  >
                    Посмотреть товары
                    <Icon name="arrow_forward" className="text-base" />
                  </a>
                </div>
              </div>
            </div>
          ) : null}

          {stats?.drafts && drafts > 0 ? (
            <DraftsNote
              drafts={stats.drafts}
              before={job.phase === "validate"}
              templateColumns={job.importer_slug === "xlsx"}
              productsHref={productsHref}
            />
          ) : null}

          {/* «Доехало до витрины» — только когда до неё правда ничего не
              мешает: черновики тоже записаны без ошибок, но покупатели их
              не видят. */}
          {reasons.length === 0 &&
          warnings.length === 0 &&
          products.length === 0 &&
          pending === 0 &&
          drafts === 0 ? (
            <p className="rounded-xl bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
              Всё, что было в выгрузке, записано в каталог без замечаний.
            </p>
          ) : null}
        </div>
      )}
    </BottomSheet>
  );
}

function Counters({ job }: { job: ImportJob }) {
  const stats = job.stats;
  if (!stats) return null;
  // «Загружено» здесь стояло над `parsed_rows` — это «прочитано из файла», а
  // не «попало на витрину». Рядом с плиткой «не загрузилось» два числа читались
  // как противоречие: прочитано 223, не загрузилось 21, а на витрине 202.
  const cells: { label: string; value: number | null }[] = [
    { label: "Прочитано", value: stats.parsedRows },
    { label: "Новых", value: stats.created },
    // Изменённые, а не все уже бывшие: `updated` сервер отдаёт и товару без
    // правок. У импорта до поля `changed` — как раньше.
    { label: "Изменено", value: stats.changed ?? stats.updated },
    { label: "Удалено", value: stats.deleted },
  ];
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {cells.map((cell) => (
        <div key={cell.label} className="rounded-lg bg-gray-50 px-3 py-2">
          <div className="text-[11px] font-bold uppercase tracking-wider text-neutral-text-secondary">
            {cell.label}
          </div>
          {/* `null` — «сервер не считал». Ноль здесь означал бы «ничего не
              произошло», а это другой факт. */}
          <div className="text-lg font-bold tabular-nums">
            {cell.value == null ? "—" : formatNumber(cell.value)}
          </div>
        </div>
      ))}
    </div>
  );
}

/**
 * Одна причина: какие именно товары, поиск, копирование, выгрузка файлом.
 *
 * Файл собирается прямо в браузере из тех же данных, что уже на экране.
 * Отдельная ручка выгрузки не нужна: строки приехали вместе с задачей, и
 * поход за ними на сервер добавил бы адрес, но ни одной новой строки.
 */
function ReasonDetail({
  job,
  code,
  onBack,
}: {
  job: ImportJob;
  code: string;
  onBack: () => void;
}) {
  const toast = useToast();
  const [query, setQuery] = useState("");

  const stats = job.stats;
  const reason = reasonsOf(stats).find((item) => item.code === code) ?? null;
  const all = useMemo(() => rowsOf(stats, code), [stats, code]);
  const rows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return all;
    return all.filter(
      (row) =>
        row.subject.toLowerCase().includes(needle) ||
        row.text.toLowerCase().includes(needle),
    );
  }, [all, query]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(asText(rows));
      toast("Список скопирован");
    } catch {
      toast("Браузер не дал скопировать. Скачайте файлом.", "error");
    }
  };

  const download = () =>
    downloadCsv(
      "Название;Артикул;Что не так",
      rows.map(
        (row) =>
          `${csvCell(row.name || row.subject)};${csvCell(row.sku || "")};${csvCell(row.text)}`,
      ),
      `не-загрузилось-${code}`,
    );

  return (
    <div className="flex flex-col gap-3">
      <button
        type="button"
        onClick={onBack}
        className="inline-flex items-center gap-1 self-start text-sm font-bold text-primary"
      >
        <Icon name="arrow_back" className="text-base" />
        Ко всем причинам
      </button>

      <div>
        <h3 className="text-base font-bold text-neutral-text">
          {reason
            ? `${formatNumber(reason.count)} ${pluralize(reason.count, ["товар", "товара", "товаров"])}: ${reasonTitle(reason)}`
            : "Разбор причины"}
        </h3>
        {/* Свой выход у каждого кода — это и есть смысл кодов (NEC-548). Общий
            абзац стоял и под `row_invalid`, где «не хватает поля» неправда. */}
        <p className="mt-1 text-[13px] text-neutral-text-secondary">
          {codeAdvice(code) ??
            "Выгрузку мы прочитали целиком и увидели, что у этих товаров чего-то не хватает. Список можно передать тому, кто ведёт ваш магазин."}
        </p>
        {reason && reason.reason !== reasonTitle(reason) ? (
          <p className="mt-1 text-[13px] text-neutral-text-secondary">
            Как это выглядит в выгрузке: {reason.reason}.
          </p>
        ) : null}
      </div>

      <div className="flex flex-wrap gap-2">
        <label className="relative min-w-[200px] flex-1">
          <Icon name="search" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-neutral-text-secondary" />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Поиск по артикулу"
            className="h-11 w-full rounded-lg border border-neutral-border bg-white pl-10 pr-3 text-sm"
          />
        </label>
        <button
          type="button"
          onClick={() => void copy()}
          className="inline-flex h-11 items-center gap-2 rounded-lg border border-neutral-border px-3 text-sm font-bold"
        >
          <Icon name="content_copy" className="text-lg" />
          Скопировать
        </button>
        <button
          type="button"
          onClick={download}
          className="inline-flex h-11 items-center gap-2 rounded-lg border border-neutral-border px-3 text-sm font-bold"
        >
          <Icon name="download" className="text-lg" />
          Скачать файлом
        </button>
      </div>

      {stats?.parseIssuesTruncated ? (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-[13px] text-amber-900">
          Показана первая тысяча строк: их оказалось слишком много, чтобы сохранить
          все. Число выше при этом настоящее.
        </p>
      ) : null}

      <div className="overflow-hidden rounded-lg border border-neutral-border">
        {rows.length === 0 ? (
          <p className="p-4 text-sm text-neutral-text-secondary">
            {all.length === 0
              ? "Построчного списка по этой причине нет: импорт прошёл до того, как мы научились его сохранять."
              : "По этому запросу ничего не нашлось."}
          </p>
        ) : (
          <ul className="divide-y divide-gray-100">
            {rows.slice(0, 200).map((row, index) => (
              <li
                key={`${row.subject}-${index}`}
                className="flex flex-wrap items-baseline gap-x-3 px-3 py-2 text-[13px]"
              >
                {/* Название и артикул впереди: по ним компания найдёт товар у
                    себя. `subject` — внутренний идентификатор выгрузки, и он
                    остаётся только там, где больше ничего нет. */}
                <span className="font-bold text-neutral-text">
                  {row.name || row.subject || "—"}
                </span>
                {row.sku ? <code className="font-mono">{row.sku}</code> : null}
                <span className="text-neutral-text-secondary">{row.text}</span>
              </li>
            ))}
          </ul>
        )}
      </div>

      {rows.length > 200 ? (
        <p className="text-[13px] text-neutral-text-secondary">
          Показаны первые 200 из {formatNumber(rows.length)}. Полный список — в файле.
        </p>
      ) : null}
    </div>
  );
}

/**
 * Код для строк, у которых кода нет.
 *
 * Импорты, прошедшие до NEC-548, несут только `parse_errors` — склеенные
 * строки без кода. Показать их всё равно надо: иначе плитка обещает «не
 * загрузилось 15», а отчёт объясняет десять, и пять товаров пропадают из
 * разговора вместе с доверием к числу.
 */
const LEGACY_CODE = "__legacy__";

/** Разбивает «Товар <id>: <причина>» так же, как это делает сервер. */
function splitLine(line: string): ParseIssueRow {
  const at = line.indexOf(": ");
  if (at < 0) return { code: LEGACY_CODE, subject: "", text: line.trim() };
  return {
    code: LEGACY_CODE,
    subject: line.slice(0, at).trim(),
    text: line.slice(at + 2).trim(),
  };
}

/**
 * Причины отказов, а если их не сохранили — одна общая по сырым строкам.
 *
 * Группировать сырые строки по тексту здесь не начинаем: одна и та же беда
 * бывает сформулирована по-разному для товара и для варианта, и счётчик
 * делился бы пополам. Для старых импортов честнее один блок с полным списком,
 * чем несколько блоков с неверными числами.
 */
function reasonsOf(stats: ImportJob["stats"]): ParseReasonRow[] {
  const reasons = stats?.parseReasons ?? [];
  if (reasons.length > 0) return reasons;
  const raw = stats?.parseErrors ?? [];
  if (raw.length === 0) return [];
  return [
    {
      code: LEGACY_CODE,
      reason: "не разобрались строки выгрузки",
      count: raw.length,
      samples: [],
    },
  ];
}

/** Строки одной причины. У старых импортов — разобранные из сырых строк. */
function rowsOf(stats: ImportJob["stats"], code: string): ParseIssueRow[] {
  if (code === LEGACY_CODE) return (stats?.parseErrors ?? []).map(splitLine);
  return (stats?.parseIssues ?? []).filter((row) => row.code === code);
}

function asText(rows: ParseIssueRow[]): string {
  return rows
    .map((row) =>
      [row.name || row.subject, row.sku, row.text].filter(Boolean).join(" · "),
    )
    .join("\n");
}

/**
 * Файл со строками, собранный прямо в браузере.
 *
 * Точка с запятой и BOM — ради Excel: с запятой он кладёт всю строку в одну
 * ячейку, без BOM показывает кириллицу кракозябрами. Файл открывают именно в
 * нём, чтобы отправить поставщику.
 *
 * Отдельной ручки выгрузки не нужно: строки приехали вместе с задачей, и поход
 * за ними на сервер добавил бы адрес, но ни одной новой строки.
 */
function downloadCsv(header: string, lines: string[], name: string): void {
  const csv = [header, ...lines].join("\r\n");
  const blob = new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${name}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

/**
 * Заголовок причины: человеческое название по коду.
 *
 * `reason` с сервера — самая частая формулировка ПАРСЕРА («цена — цена
 * пуста»). Она полезна ниже, как «вот что написано в выгрузке», но заголовком
 * быть не должна: одна и та же беда звучит по-разному у товара и у варианта.
 */
function reasonTitle(reason: ParseReasonRow): string {
  if (reason.code === LEGACY_CODE) return reason.reason;
  const label = codeLabel(reason.code);
  return label === reason.code ? reason.reason : label;
}

/** Причина, по которой товар всё-таки приехал: ни одна её строка не блокирует. */
function isWarning(stats: ImportJob["stats"], code: string): boolean {
  if (code === LEGACY_CODE) return false;
  const rows = (stats?.parseIssues ?? []).filter((row) => row.code === code);
  return rows.length > 0 && rows.every((row) => row.blocking === false);
}

function csvCell(value: string): string {
  return /[";\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
}
