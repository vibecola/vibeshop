"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import {
  companyLabel,
  formatExtensions,
  importerName,
  type CompanyImporters,
  type ImporterInfo,
} from "@/lib/company-importers";
import { EMPTY_QUERY, searchCompanies, type CompanyDoc } from "@/lib/admin-companies";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Выдать компании парсер.
 *
 * Два поля и ничего больше: кому и какой формат. Выбирать «как назначить»
 * не из чего — выданный парсер просто становится ещё одним пунктом в мастере
 * импорта, главного среди них нет.
 *
 * Официальный шаблон в списке не предлагается: он доступен всем и так,
 * `_company_importers_payload` всегда ставит его первым. Выдать его — значит
 * не изменить ничего.
 *
 * Компанию ищем в Typesense той же выдачей, что и `/admin/companies`:
 * списочной ручки для компаний в api-server нет и заводить её незачем.
 *
 * Поверхность — общая шторка кабинета (`components/cabinet/BottomSheet`), та
 * же, что и у всех вопросов в кабинете и админке. Своя рамка здесь повторяла
 * её приметы вручную (снизу на телефоне, окном на десктопе, Escape, клик по
 * фону) и всё равно расходилась: замка прокрутки под собой у неё не было, а
 * жестом она не утягивалась.
 */


type Props = {
  open: boolean;
  importers: ImporterInfo[];
  /** Компания, из строки которой открыли. `null` — компанию ещё выбирают. */
  row: CompanyImporters | null;
  onClose: () => void;
  onSubmit: (companyId: number, slug: string) => void;
};

export function AssignSheet({ open, importers, row, onClose, onSubmit }: Props) {
  const assignable = useMemo(
    () => importers.filter((importer) => !importer.is_default),
    [importers],
  );

  const [companyId, setCompanyId] = useState<number | null>(row?.company_id ?? null);
  const [companyName, setCompanyName] = useState(row ? companyLabel(row) : "");
  const [slug, setSlug] = useState(assignable[0]?.slug ?? "");
  // Счётчик открытий, а не флаг: им же перемонтируется поиск компании, и
  // считать надо именно открытия. Сброс по закрытию не годится — шторка в этот
  // момент ещё уезжает вниз, и поля стёрлись бы на глазах.
  const [session, setSession] = useState(0);

  useEffect(() => {
    if (!open) return;
    setCompanyId(row?.company_id ?? null);
    setCompanyName(row ? companyLabel(row) : "");
    setSlug(assignable[0]?.slug ?? "");
    setSession((n) => n + 1);
  }, [open, row, assignable]);

  /** Слаг может лежать в любой из двух таблиц — обе означают «уже выдан». */
  const alreadyAssigned = Boolean(
    row && (row.custom_importer_slug === slug || row.access_slugs.includes(slug)),
  );
  const canSubmit = companyId !== null && Boolean(slug) && !alreadyAssigned;

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title="Выдать парсер"
      subtitle="Кому и какой формат"
      footer={
        <div className="flex gap-2.5">
          <button
            type="button"
            onClick={onClose}
            className="h-12 flex-1 rounded-lg border border-neutral-border bg-white text-[15px] font-bold text-neutral-text transition-colors hover:bg-gray-50"
          >
            Отмена
          </button>
          <button
            type="button"
            disabled={!canSubmit}
            onClick={() => {
              if (companyId !== null) onSubmit(companyId, slug);
            }}
            className="h-12 flex-1 rounded-lg bg-primary text-[15px] font-bold text-white transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Выдать
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-5">
        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary">
            Компания
          </h3>
          {row ? (
            <p className="rounded-lg bg-gray-50 px-3 py-2.5 text-sm font-semibold text-neutral-text">
              {companyName}
            </p>
          ) : (
            <CompanyPicker
              key={session}
              selectedId={companyId}
              selectedName={companyName}
              onPick={(doc) => {
                setCompanyId(Number(doc.id));
                setCompanyName(doc.name);
              }}
              onReset={() => {
                setCompanyId(null);
                setCompanyName("");
              }}
            />
          )}
        </section>

        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary">
            Парсер
          </h3>
          <div className="flex flex-col gap-1.5">
            {assignable.map((importer) => (
              <label
                key={importer.slug}
                className={`flex cursor-pointer items-center gap-3 rounded-lg border px-3 py-2.5 transition-colors ${
                  slug === importer.slug
                    ? "border-primary bg-primary/[0.04]"
                    : "border-neutral-border hover:bg-gray-50"
                }`}
              >
                <input
                  type="radio"
                  name="importer"
                  checked={slug === importer.slug}
                  onChange={() => setSlug(importer.slug)}
                  className="size-4 accent-primary"
                />
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-semibold text-neutral-text">
                    {importerName(importer.slug)}
                  </span>
                  <span className="block text-xs text-neutral-text-secondary">
                    {importer.slug} · {formatExtensions(importer.extensions)}
                  </span>
                </span>
              </label>
            ))}
          </div>
        </section>
        {alreadyAssigned ? (
          <p className="rounded-lg bg-gray-50 px-3 py-2.5 text-sm text-neutral-text-secondary">
            Этот парсер компании уже выдан.
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );
}

/**
 * Поиск компании по названию.
 *
 * Ответ применяется только если он последний: при быстром вводе выдача раннего
 * запроса может прийти позже актуальной и перезаписать её. Та же поправка
 * сделана в `CompaniesClient` и на `/products`.
 */
function CompanyPicker({
  selectedId,
  selectedName,
  onPick,
  onReset,
}: {
  selectedId: number | null;
  selectedName: string;
  onPick: (doc: CompanyDoc) => void;
  onReset: () => void;
}) {
  const [text, setText] = useState("");
  const [hits, setHits] = useState<CompanyDoc[]>([]);
  const [searching, setSearching] = useState(false);
  const requestId = useRef(0);

  useEffect(() => {
    if (selectedId !== null) return;
    const query = text.trim();
    if (!query) {
      setHits([]);
      return;
    }

    const timer = setTimeout(() => {
      const id = ++requestId.current;
      setSearching(true);
      void searchCompanies({ ...EMPTY_QUERY, search: query })
        .then((result) => {
          if (id !== requestId.current) return;
          setHits(result.companies);
        })
        .catch(() => {
          if (id === requestId.current) setHits([]);
        })
        .finally(() => {
          if (id === requestId.current) setSearching(false);
        });
    }, SEARCH_DEBOUNCE_MS);

    return () => clearTimeout(timer);
  }, [text, selectedId]);

  if (selectedId !== null) {
    return (
      <div className="flex items-center gap-2 rounded-lg bg-gray-50 py-1 pl-3 pr-1">
        <span className="min-w-0 flex-1 truncate text-sm font-semibold text-neutral-text">
          {selectedName}
        </span>
        <span className="text-xs text-neutral-text-secondary">id {selectedId}</span>
        <button
          type="button"
          onClick={() => {
            onReset();
            setText("");
          }}
          className="flex size-10 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors hover:bg-gray-200"
          aria-label="Выбрать другую компанию"
        >
          <span className="material-symbols-outlined text-lg">close</span>
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <input
        type="search"
        value={text}
        autoFocus
        onChange={(e) => setText(e.target.value)}
        placeholder="Название компании"
        className="h-11 rounded-lg border border-neutral-border px-3 text-sm text-neutral-text outline-none focus:border-primary"
      />
      {searching ? (
        <p className="px-1 text-xs text-neutral-text-secondary">Ищем…</p>
      ) : null}
      {!searching && text.trim() && hits.length === 0 ? (
        <p className="px-1 text-xs text-neutral-text-secondary">Ничего не нашлось</p>
      ) : null}
      {hits.length > 0 ? (
        <ul className="max-h-56 overflow-y-auto rounded-lg border border-neutral-border">
          {hits.map((doc) => (
            <li key={doc.id}>
              <button
                type="button"
                onClick={() => onPick(doc)}
                className="flex w-full items-center gap-2 border-b border-neutral-border/60 px-3 py-2.5 text-left transition-colors last:border-0 hover:bg-gray-50"
              >
                <span className="min-w-0 flex-1 truncate text-sm font-medium text-neutral-text">
                  {doc.name}
                </span>
                <span className="text-xs text-neutral-text-secondary">id {doc.id}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
