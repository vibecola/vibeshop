"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { usePhone } from "@/components/cabinet/usePhone";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { useToast } from "@/components/ui/Toast";
import {
  assignImporter,
  companyLabel,
  companySlugs,
  DEFAULT_IMPORTER,
  fetchCompaniesWithImporters,
  fetchImporters,
  formatExtensions,
  importerName,
  removeImporter,
  type CompanyImporters,
  type ImporterInfo,
} from "@/lib/company-importers";

import { AssignSheet } from "./AssignSheet";

/**
 * Компании со своим парсером — /admin/importers.
 *
 * У компании есть список парсеров, и на экране он один список: официальный
 * шаблон доступен всем и в строке не показывается, а выданный формат просто
 * становится ещё одним пунктом в мастере импорта. Главного среди них нет —
 * формат выбирает человек при загрузке.
 *
 * В базе список собран из двух таблиц (см. `src/lib/company-importers.ts`), но
 * это её устройство, а не вопрос, с которым сюда приходят. Показывать колонки
 * «основной» и «дополнительные» значило бы отвечать на вопрос, которого никто
 * не задаёт, и обещать разницу, которой в мастере нет.
 *
 * На телефоне таблица в 720px прятала бы «+ Парсер» за правым краем: там строка
 * становится карточкой «компания → чипы → кнопка» (`usePhone`: другое дерево,
 * а не стили), и действия у неё те же.
 */

type State = "loading" | "ready" | "error";

export function ImportersClient() {
  const toast = useToast();
  const confirm = useConfirm();
  const phone = usePhone();

  const [rows, setRows] = useState<CompanyImporters[]>([]);
  const [importers, setImporters] = useState<ImporterInfo[]>([]);
  const [state, setState] = useState<State>("loading");
  const [error, setError] = useState("");
  // Кому выдаём, и открыта ли шторка — два разных состояния: закрытая шторка
  // уезжает вниз переходом, и стереть строку компании в момент нажатия значило
  // бы подменить её на выбор компании прямо на глазах.
  const [assigning, setAssigning] = useState<CompanyImporters | "new" | null>(null);
  const [assignOpen, setAssignOpen] = useState(false);

  const openAssign = useCallback((target: CompanyImporters | "new") => {
    setAssigning(target);
    setAssignOpen(true);
  }, []);
  /** id компании, по которой идёт запрос: блокирует её кнопки, не весь экран. */
  const [busy, setBusy] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      const [companies, registry] = await Promise.all([
        fetchCompaniesWithImporters(),
        fetchImporters(),
      ]);
      setRows(companies);
      setImporters(registry);
      setState("ready");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось загрузить список.");
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  /**
   * Общая обёртка действия: показать ошибку словами и перечитать список.
   *
   * Список перечитывается целиком, а не правится на месте: снятие парсера
   * бывает двумя запросами сразу, и повторять здесь правило «из какой таблицы
   * он ушёл» значило бы завести вторую копию этого правила.
   */
  const run = useCallback(
    async (companyId: number, action: () => Promise<void>, done: string) => {
      setBusy(companyId);
      try {
        await action();
        await load();
        toast(done);
      } catch (e) {
        toast(e instanceof Error ? e.message : "Не удалось сохранить.", "error");
      } finally {
        setBusy(null);
      }
    },
    [load, toast],
  );

  const remove = useCallback(
    async (row: CompanyImporters, slug: string) => {
      const last = companySlugs(row).length === 1;
      const ok = await confirm({
        title: "Убрать парсер?",
        message:
          `«${companyLabel(row)}» перестанет видеть формат «${importerName(slug)}» при импорте.` +
          (last ? " Останется только официальный шаблон." : ""),
        confirmLabel: "Убрать",
        danger: true,
        icon: "tune",
      });
      if (!ok) return;
      await run(row.company_id, () => removeImporter(row, slug), "Парсер убран");
    },
    [confirm, run],
  );

  const assign = useCallback(
    async (companyId: number, slug: string) => {
      setAssignOpen(false);
      await run(companyId, () => assignImporter(companyId, slug), "Парсер выдан");
    },
    [run],
  );

  return (
    <AdminPage
      title="Парсеры компаний"
      description="Кому выдан разбор выгрузки в своём формате. Официальный шаблон доступен всем."
      actions={
        <button
          type="button"
          onClick={() => openAssign("new")}
          disabled={state !== "ready"}
          className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <span className="material-symbols-outlined text-lg">add</span>
          Выдать парсер
        </button>
      }
    >
      {state === "loading" ? <Skeleton /> : null}

      {state === "error" ? (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-neutral-border bg-white px-8 py-12 text-center">
          <span className="material-symbols-outlined text-[34px] text-neutral-text-secondary">
            cloud_off
          </span>
          <p className="text-sm font-medium text-neutral-text">{error}</p>
          <button
            type="button"
            onClick={() => {
              setState("loading");
              void load();
            }}
            className="inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
          >
            <span className="material-symbols-outlined text-lg">refresh</span>
            Повторить
          </button>
        </div>
      ) : null}

      {state === "ready" ? (
        <>
          {rows.length === 0 ? (
            <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-neutral-border bg-white px-8 py-12 text-center">
              <span className="material-symbols-outlined text-[40px] text-neutral-text-secondary">
                tune
              </span>
              <p className="text-sm font-medium text-neutral-text">
                Ни одной компании со своим парсером
              </p>
              <p className="max-w-md text-sm text-neutral-text-secondary">
                Все грузят каталог официальным шаблоном. Выдайте парсер компании, которая
                присылает выгрузку в своём формате.
              </p>
            </div>
          ) : phone ? (
            <CompaniesCards
              rows={rows}
              busy={busy}
              onAssign={openAssign}
              onRemove={remove}
            />
          ) : (
            <CompaniesTable
              rows={rows}
              busy={busy}
              onAssign={openAssign}
              onRemove={remove}
            />
          )}

          <ImporterReference importers={importers} />
        </>
      ) : null}

      {/* Шторка стоит всегда, а не по условию: закрытая она уезжает вниз
          переходом, и жест доводит её до края сам. Строка компании держится до
          конца ухода, поля сбрасываются на открытии. */}
      <AssignSheet
        open={assignOpen}
        importers={importers}
        /** Строка компании, если открыли из неё: тогда компанию не выбирают заново. */
        row={assigning === null || assigning === "new" ? null : assigning}
        onClose={() => setAssignOpen(false)}
        onSubmit={assign}
      />
    </AdminPage>
  );
}

function CompaniesTable({
  rows,
  busy,
  onAssign,
  onRemove,
}: {
  rows: CompanyImporters[];
  busy: number | null;
  onAssign: (row: CompanyImporters) => void;
  onRemove: (row: CompanyImporters, slug: string) => void;
}) {
  // На телефоне — карточка на компанию: таблица в 720px прятала кнопку
  // «Парсер» за правым краем, то есть ровно то, зачем сюда приходят.
  const phone = usePhone();

  if (phone) {
    return (
      <div className="flex flex-col gap-2.5">
        {rows.map((row) => {
          const locked = busy === row.company_id;
          const slugs = companySlugs(row);
          return (
            <div
              key={row.company_id}
              className={`rounded-xl border border-neutral-border bg-white p-4 shadow-sm ${locked ? "opacity-50" : ""}`}
            >
              <div className="flex items-center gap-3">
                <CompanyLogo row={row} />
                <div className="min-w-0 flex-1">
                  <Link
                    href={`/admin/companies/${row.company_id}`}
                    className="block truncate font-semibold text-neutral-text hover:text-primary"
                  >
                    {companyLabel(row)}
                  </Link>
                  <p className="text-xs text-neutral-text-secondary">
                    id {row.company_id}
                    {row.company === null ? " · компания удалена" : ""}
                  </p>
                </div>
                <button
                  type="button"
                  disabled={locked}
                  onClick={() => onAssign(row)}
                  aria-label="Выдать парсер"
                  className="flex size-11 shrink-0 items-center justify-center rounded-lg border border-neutral-border bg-white text-neutral-text transition-colors hover:bg-gray-50 disabled:cursor-not-allowed"
                >
                  <span className="material-symbols-outlined text-xl">add</span>
                </button>
              </div>
              {slugs.length ? (
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {slugs.map((slug) => (
                    <span
                      key={slug}
                      className="inline-flex items-center gap-1 rounded-full bg-primary/10 py-1.5 pl-3 pr-1 text-xs font-bold text-primary"
                    >
                      {importerName(slug)}
                      <button
                        type="button"
                        disabled={locked}
                        onClick={() => onRemove(row, slug)}
                        aria-label={`Убрать парсер ${importerName(slug)}`}
                        className="flex size-7 items-center justify-center rounded-full text-primary/70 transition-colors hover:bg-rose-100 hover:text-rose-600 disabled:cursor-not-allowed"
                      >
                        <span className="material-symbols-outlined text-[16px]">close</span>
                      </button>
                    </span>
                  ))}
                </div>
              ) : (
                <p className="mt-2 text-xs text-neutral-text-secondary">Парсеров нет: только общий шаблон.</p>
              )}
            </div>
          );
        })}
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-neutral-border bg-white shadow-sm">
      <table className="w-full min-w-[720px] text-sm">
        <thead>
          <tr className="border-b border-neutral-border text-left text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary">
            <th className="px-4 py-3">Компания</th>
            <th className="px-4 py-3">Парсеры</th>
            <th className="px-4 py-3 text-right">Действия</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const locked = busy === row.company_id;
            const slugs = companySlugs(row);

            return (
              <tr
                key={row.company_id}
                className={`border-b border-neutral-border/60 align-top last:border-0 ${
                  locked ? "opacity-50" : ""
                }`}
              >
                <td className="px-4 py-3">
                  <div className="flex items-center gap-3">
                    <CompanyLogo row={row} />
                    <div className="min-w-0">
                      <Link
                        href={`/admin/companies/${row.company_id}`}
                        className="block truncate font-semibold text-neutral-text hover:text-primary"
                      >
                        {companyLabel(row)}
                      </Link>
                      <p className="text-xs text-neutral-text-secondary">
                        id {row.company_id}
                        {row.company === null ? " · компания удалена" : ""}
                      </p>
                    </div>
                  </div>
                </td>

                <td className="px-4 py-3">
                  <div className="flex flex-wrap gap-1.5">
                    {slugs.map((slug) => (
                      <span
                        key={slug}
                        className="inline-flex items-center gap-1 rounded-full bg-primary/10 py-1 pl-2.5 pr-1 text-xs font-bold text-primary"
                      >
                        {importerName(slug)}
                        <span className="font-mono text-[10px] font-medium opacity-60">
                          {slug}
                        </span>
                        <button
                          type="button"
                          disabled={locked}
                          onClick={() => onRemove(row, slug)}
                          title="Убрать парсер"
                          className="flex size-5 items-center justify-center rounded-full text-primary/70 transition-colors hover:bg-rose-100 hover:text-rose-600 disabled:cursor-not-allowed"
                        >
                          <span className="material-symbols-outlined text-[14px]">close</span>
                        </button>
                      </span>
                    ))}
                  </div>
                </td>

                <td className="px-4 py-3">
                  <div className="flex justify-end">
                    <button
                      type="button"
                      disabled={locked}
                      onClick={() => onAssign(row)}
                      className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50 disabled:cursor-not-allowed"
                    >
                      <span className="material-symbols-outlined text-lg">add</span>
                      Парсер
                    </button>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

type ListProps = Parameters<typeof CompaniesTable>[0];

/**
 * Телефонный список: карточка на компанию. Чипы переносятся, их крестик —
 * отдельная цель в 32px с подписью, потому что `title` на телефоне не читается.
 */
function CompaniesCards({ rows, busy, onAssign, onRemove }: ListProps) {
  return (
    <div className="flex flex-col gap-2">
      {rows.map((row) => {
        const locked = busy === row.company_id;
        const slugs = companySlugs(row);

        return (
          <div
            key={row.company_id}
            className={`flex flex-col gap-3 rounded-xl border border-neutral-border bg-white p-4 shadow-sm ${
              locked ? "opacity-50" : ""
            }`}
          >
            <div className="flex items-center gap-3">
              <CompanyLogo row={row} />
              <div className="min-w-0">
                <Link
                  href={`/admin/companies/${row.company_id}`}
                  className="line-clamp-2 font-semibold leading-snug text-neutral-text"
                >
                  {companyLabel(row)}
                </Link>
                <p className="text-xs text-neutral-text-secondary">
                  id {row.company_id}
                  {row.company === null ? " · компания удалена" : ""}
                </p>
              </div>
            </div>

            {slugs.length > 0 ? (
              <div className="flex flex-wrap gap-2">
                {slugs.map((slug) => (
                  <span
                    key={slug}
                    className="inline-flex h-8 min-w-0 max-w-full items-center gap-1 rounded-full bg-primary/10 pl-3 text-xs font-bold text-primary"
                  >
                    <span className="truncate">{importerName(slug)}</span>
                    <span className="shrink-0 font-mono text-[10px] font-medium opacity-60">
                      {slug}
                    </span>
                    <button
                      type="button"
                      disabled={locked}
                      onClick={() => onRemove(row, slug)}
                      aria-label={`Убрать парсер «${importerName(slug)}»`}
                      className="flex size-8 shrink-0 items-center justify-center rounded-full text-primary/70 transition-colors active:bg-rose-100 active:text-rose-600 disabled:cursor-not-allowed"
                    >
                      <span className="material-symbols-outlined text-[16px]">close</span>
                    </button>
                  </span>
                ))}
              </div>
            ) : null}

            <button
              type="button"
              disabled={locked}
              onClick={() => onAssign(row)}
              className="inline-flex h-10 w-full items-center justify-center gap-1.5 rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50 disabled:cursor-not-allowed"
            >
              <span className="material-symbols-outlined text-lg">add</span>
              Парсер
            </button>
          </div>
        );
      })}
    </div>
  );
}

/**
 * Логотип компании. `logo_thumbnail` приезжает join'ом api-server, и его может
 * не быть вовсе: тогда рисуем плашку, а не пустую дырку в строке.
 */
function CompanyLogo({ row }: { row: CompanyImporters }) {
  const src = row.company?.logo_thumbnail || row.company?.logo;
  if (!src) {
    return (
      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-gray-100">
        <span className="material-symbols-outlined text-lg text-gray-400">storefront</span>
      </span>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element -- адрес приходит из БД
    <img
      src={src}
      alt=""
      className="size-9 shrink-0 rounded-lg border border-gray-100 object-cover"
    />
  );
}

/**
 * Справочник парсеров под таблицей.
 *
 * Слаг сам по себе не говорит ничего («mtmltd» принимает .txt, «tilda» —
 * .json), а выбирать из семи строк придётся до того, как файл попробуют
 * загрузить. Список приходит из реестра сервиса, а не из константы здесь:
 * разошедшаяся копия означала бы формат, который предлагают выбрать и который
 * потом не проходит проверку.
 */
function ImporterReference({ importers }: { importers: ImporterInfo[] }) {
  if (importers.length === 0) return null;

  return (
    <details className="rounded-xl border border-neutral-border bg-white px-4 py-3 text-sm">
      <summary className="flex cursor-pointer list-none items-center gap-2 font-bold text-neutral-text">
        <span className="material-symbols-outlined text-lg text-primary">help</span>
        Какие парсеры есть
      </summary>
      <div className="mt-3 flex flex-col gap-2 border-t border-neutral-border/60 pt-3">
        {importers.map((importer) => (
          <div key={importer.slug} className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
            <span className="font-semibold text-neutral-text">
              {importerName(importer.slug)}
            </span>
            <span className="font-mono text-xs text-neutral-text-secondary">
              {importer.slug}
            </span>
            <span className="text-xs text-neutral-text-secondary">
              {formatExtensions(importer.extensions)}
            </span>
            {importer.slug === DEFAULT_IMPORTER ? (
              <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-neutral-text-secondary">
                доступен всем
              </span>
            ) : null}
          </div>
        ))}
      </div>
    </details>
  );
}

function Skeleton() {
  return (
    <div className="flex flex-col gap-2">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="h-16 animate-pulse rounded-xl bg-gray-100" />
      ))}
    </div>
  );
}
