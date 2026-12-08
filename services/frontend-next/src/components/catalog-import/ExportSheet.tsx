"use client";

import { useEffect, useMemo, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons/Icon";
import { useToast } from "@/components/ui/Toast";
import { downloadCatalogExport, fetchExportOverview } from "@/lib/catalog-export";
import {
  categoryNote,
  downloadedToast,
  downloadState,
  exportableProducts,
  filterCategories,
  pluralProducts,
  selectedProducts,
  type ExportOverview,
  type ExportSelection,
} from "@/lib/catalog-export-logic";
import { formatNumber } from "@/lib/catalog-import";
import type { ImportScope } from "@/lib/catalog-import-scope";

/**
 * Выгрузка каталога в файл шаблона: весь или по категориям.
 *
 * Шторка, а не отдельный экран: выбор короткий, а после скачивания человек
 * остаётся на пульте, откуда потом и загружает поправленный файл.
 *
 * Ниже списка — одна строка о главном: колонка «Категория» в файле бывает двух
 * видов, и номер в ней не надо «исправлять» на название, иначе товар уйдёт в
 * папку и потеряет выбранную вручную категорию.
 */
export function ExportSheet({ scope, onClose }: { scope: ImportScope; onClose: () => void }) {
  const toast = useToast();
  const [overview, setOverview] = useState<ExportOverview | null>(null);
  const [loadError, setLoadError] = useState("");
  const [mode, setMode] = useState<"all" | "picked">("all");
  const [picked, setPicked] = useState<number[]>([]);
  const [uncategorized, setUncategorized] = useState(false);
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let stopped = false;
    fetchExportOverview(scope)
      .then((data) => {
        if (!stopped) setOverview(data);
      })
      .catch((e: unknown) => {
        if (!stopped) setLoadError(e instanceof Error ? e.message : "Не удалось получить категории.");
      });
    return () => {
      stopped = true;
    };
  }, [scope]);

  const selection: ExportSelection = useMemo(
    () => (mode === "all" ? { mode } : { mode, categoryIds: picked, uncategorized }),
    [mode, picked, uncategorized],
  );
  const counts = overview
    ? selectedProducts(overview, selection)
    : { products: 0, withoutSku: 0 };
  const state = downloadState(counts, selection);
  const everything = overview ? selectedProducts(overview, { mode: "all" }) : counts;
  const visible = overview ? filterCategories(overview.categories, query) : [];

  const toggle = (id: number) =>
    setPicked((current) =>
      current.includes(id) ? current.filter((item) => item !== id) : [...current, id],
    );

  const download = async () => {
    setBusy(true);
    try {
      const result = await downloadCatalogExport(scope, selection);
      toast(downloadedToast(result.products, result.skipped));
      onClose();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось скачать файл.", "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <BottomSheet
      open
      onClose={onClose}
      dismissible={!busy}
      title="Выгрузить каталог"
      subtitle="Файл в формате шаблона импорта"
      toolbar={
        overview && mode === "picked" && overview.categories.length > 8 ? (
          <label className="flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-3">
            <Icon name="search" className="text-lg text-neutral-text-secondary" />
            <input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Найти категорию"
              className="h-full min-w-0 flex-1 bg-transparent text-sm outline-none"
            />
          </label>
        ) : undefined
      }
      footer={
        <div className="flex flex-col gap-2">
          {state.hint && overview ? (
            <p className="text-[13px] text-neutral-text-secondary">{state.hint}</p>
          ) : null}
          <button
            type="button"
            disabled={!overview || state.disabled || busy}
            onClick={() => void download()}
            className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-primary px-4 text-sm font-bold text-white shadow-sm hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Icon
              name={busy ? "progress_activity" : "download"}
              className={busy ? "animate-spin text-xl" : "text-xl"}
            />
            {busy ? "Собираем файл…" : state.label}
          </button>
        </div>
      }
    >
      {loadError ? (
        <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">{loadError}</p>
      ) : !overview ? (
        <div className="flex flex-col gap-2">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-12 animate-pulse rounded-lg bg-gray-100" />
          ))}
        </div>
      ) : overview.total === 0 ? (
        <p className="text-sm text-neutral-text-secondary">
          В каталоге пока нет товаров — выгружать нечего.
        </p>
      ) : (
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-2" role="radiogroup" aria-label="Что выгрузить">
            <ModeOption
              checked={mode === "all"}
              title="Весь каталог"
              note={`${formatNumber(everything.products)} ${pluralProducts(everything.products)}`}
              onSelect={() => setMode("all")}
            />
            <ModeOption
              checked={mode === "picked"}
              title="Выбранные категории"
              note="Категория берётся вместе с подкатегориями"
              onSelect={() => setMode("picked")}
            />
          </div>

          {mode === "picked" ? (
            <div className="flex flex-col gap-1">
              {overview.uncategorized > 0 ? (
                <CheckRow
                  checked={uncategorized}
                  title="Товары без категории"
                  note={
                    overview.uncategorized_without_sku
                      ? `Их папки ещё ждут категории · без артикула ${formatNumber(overview.uncategorized_without_sku)} — не войдут`
                      : "Их папки ещё ждут категории"
                  }
                  count={overview.uncategorized - (overview.uncategorized_without_sku ?? 0)}
                  onToggle={() => setUncategorized((value) => !value)}
                />
              ) : null}
              {visible.map((category) => (
                <CheckRow
                  key={category.id}
                  checked={picked.includes(category.id)}
                  title={category.path}
                  note={categoryNote(category)}
                  count={exportableProducts(category)}
                  onToggle={() => toggle(category.id)}
                />
              ))}
              {visible.length === 0 ? (
                <p className="px-1 py-3 text-sm text-neutral-text-secondary">
                  {query ? "Ничего не нашлось." : "Товаров с категорией нет."}
                </p>
              ) : null}
              {picked.length > 0 ? (
                <button
                  type="button"
                  onClick={() => setPicked([])}
                  className="self-start px-1 py-1 text-sm font-bold text-primary"
                >
                  Снять отметки
                </button>
              ) : null}
            </div>
          ) : null}

          <div className="flex items-start gap-2 rounded-lg bg-sky-50 px-3 py-2.5 text-[13px] text-neutral-text-secondary">
            <Icon name="info" className="mt-0.5 shrink-0 text-base text-primary" />
            <p>
              Файл можно поправить и загрузить обратно через «Добавить товары → Файлом». В
              колонке «Категория» у товаров из ваших папок стоит название папки, у разложенных
              вручную — номер категории вида <b className="text-neutral-text">[#123]</b>. Номер
              оставьте как есть, если не хотите перенести товар.
            </p>
          </div>
        </div>
      )}
    </BottomSheet>
  );
}

function ModeOption({
  checked,
  title,
  note,
  onSelect,
}: {
  checked: boolean;
  title: string;
  note: string;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={checked}
      onClick={onSelect}
      className={`flex items-center gap-3 rounded-xl border px-3 py-3 text-left transition-colors ${
        checked ? "border-primary bg-primary/5" : "border-neutral-border bg-white hover:bg-gray-50"
      }`}
    >
      {checked ? (
        <Icon name="radio_button_checked" className="shrink-0 text-xl text-primary" />
      ) : (
        <Icon name="radio_button_unchecked" className="shrink-0 text-xl text-neutral-text-secondary" />
      )}
      <span className="min-w-0">
        <span className="block text-sm font-bold text-neutral-text">{title}</span>
        <span className="block text-[13px] text-neutral-text-secondary">{note}</span>
      </span>
    </button>
  );
}

function CheckRow({
  checked,
  title,
  note,
  count,
  onToggle,
}: {
  checked: boolean;
  title: string;
  note: string | null;
  count: number;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={checked}
      onClick={onToggle}
      className="flex min-h-11 items-center gap-3 rounded-lg px-1 py-2 text-left hover:bg-gray-50"
    >
      {checked ? (
        <Icon name="check_box" className="shrink-0 text-xl text-primary" />
      ) : (
        <Icon name="check_box_outline_blank" className="shrink-0 text-xl text-neutral-text-secondary" />
      )}
      <span className="min-w-0 flex-1">
        <span className="block text-sm text-neutral-text">{title}</span>
        {note ? <span className="block text-xs text-neutral-text-secondary">{note}</span> : null}
      </span>
      <span className="shrink-0 text-sm tabular-nums text-neutral-text-secondary">
        {formatNumber(count)}
      </span>
    </button>
  );
}
