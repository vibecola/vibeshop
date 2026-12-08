"use client";

import { useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { FieldError } from "@/components/cabinet/FieldError";
import { useAutoGrow } from "@/components/cabinet/useAutoGrow";
import { FileBoard } from "@/components/expert-procurement/FileBoard";
import { BTN_PRIMARY, INPUT } from "./field";
import {
  boardItems,
  reorderEntries,
  useUploads,
  type UploadEntry,
} from "@/components/expert-procurement/useUploads";
import type { UploadedFile } from "@/lib/procurement";
import { COMPANY_API } from "@/lib/procurement-company";

const LABEL = "mb-1.5 block text-[13px] font-bold text-neutral-text";
const NAME_MAX = 200;
const DESCRIPTION_MAX = 3000;
export const MAX_ITEM_FILES = 10;
/** Больше этого в рублях в форму не вводят: девять цифр, как у скидки. */
const PRICE_DIGITS = 9;

/** Товар, которого нет в каталоге компании. */
export type CustomLine = {
  kind: "custom";
  /** Ключ строки в форме; на сервер не уходит. */
  key: string;
  name: string;
  description: string;
  price_kopecks: number;
  price_from: boolean;
  files: UploadedFile[];
};

export function entryOf(file: UploadedFile, index: number): UploadEntry {
  return {
    key: `f${index}:${file.url}`,
    name: file.original_name,
    pdf: file.kind === "pdf",
    preview: null,
    file: null,
    progress: {},
    state: "done",
    uploaded: file,
    saved: null,
  };
}

/**
 * Товар не из каталога: название, описание, цена (точная или «от»), фото и PDF.
 * Файлы грузятся сразу при выборе, в предложение уходят при его отправке.
 * Характеристик нет: всё, что важно, компания пишет в описании.
 */
export function CustomItemSheet({
  open,
  line,
  onClose,
  onDone,
}: {
  open: boolean;
  /** Товар для редактирования; `null` открывает пустую форму. */
  line: CustomLine | null;
  onClose: () => void;
  onDone: (line: Omit<CustomLine, "key" | "kind">) => void;
}) {
  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      title={line ? "Товар не из каталога" : "Добавить товар не из каталога"}
    >
      {open ? <CustomItemForm key={line?.key ?? "new"} line={line} onDone={onDone} /> : null}
    </BottomSheet>
  );
}

function CustomItemForm({
  line,
  onDone,
}: {
  line: CustomLine | null;
  onDone: (line: Omit<CustomLine, "key" | "kind">) => void;
}) {
  const [name, setName] = useState(line?.name ?? "");
  const [description, setDescription] = useState(line?.description ?? "");
  const [price, setPrice] = useState(line ? String(Math.round(line.price_kopecks / 100)) : "");
  const [priceFrom, setPriceFrom] = useState(line?.price_from ?? false);
  const uploads = useUploads({ limit: MAX_ITEM_FILES, where: "у товара", base: COMPANY_API });
  const [seeded, setSeeded] = useState(false);
  const descriptionRef = useAutoGrow(description, 240);

  // Файлы сохранённого товара уже загружены.
  if (!seeded) {
    setSeeded(true);
    if (line && line.files.length > 0) uploads.setEntries(line.files.map(entryOf));
  }

  const rubles = Number(price);
  const ready = name.trim() !== "" && price !== "" && rubles > 0 && !uploads.busy && !uploads.failed;
  const waiting = uploads.busy
    ? "Дождитесь загрузки файлов"
    : uploads.failed
      ? "Не все файлы загрузились: повторите или уберите их"
      : null;

  function done() {
    if (!ready) return;
    onDone({
      name: name.trim(),
      description: description.trim(),
      price_kopecks: rubles * 100,
      price_from: priceFrom,
      files: uploads.entries.flatMap((entry) => (entry.uploaded ? [entry.uploaded] : [])),
    });
  }

  const seg = (value: boolean, label: string) => (
    <button
      type="button"
      aria-pressed={priceFrom === value}
      onClick={() => setPriceFrom(value)}
      className={`relative z-10 h-full rounded-lg px-3 text-sm font-bold transition-colors duration-base ease-out ${
        priceFrom === value ? "text-neutral-text" : "text-neutral-text-secondary"
      }`}
    >
      {label}
    </button>
  );

  return (
    <div className="flex flex-col gap-4 pb-2">
      <div>
        <label htmlFor="custom-item-name" className={LABEL}>
          Название
        </label>
        <input
          id="custom-item-name"
          autoComplete="off"
          maxLength={NAME_MAX}
          value={name}
          onChange={(event) => setName(event.target.value)}
          className={`${INPUT} max-md:text-base`}
        />
      </div>

      <div>
        <label htmlFor="custom-item-description" className={LABEL}>
          Описание
        </label>
        <textarea
          ref={descriptionRef}
          id="custom-item-description"
          rows={4}
          maxLength={DESCRIPTION_MAX}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          placeholder="Размеры, материалы, цвет, производитель"
          className={`${INPUT} resize-none leading-normal max-md:text-base`}
        />
        {description.length > DESCRIPTION_MAX - 200 ? (
          <p className="mt-1 text-right text-xs text-neutral-text-secondary">
            {description.length} из {DESCRIPTION_MAX}
          </p>
        ) : null}
      </div>

      <div>
        <label htmlFor="custom-item-price" className={LABEL}>
          Цена за единицу, ₽
        </label>
        <div className="flex items-center gap-2">
          <div
            role="group"
            aria-label="Какая цена"
            className="relative grid h-[50px] shrink-0 grid-cols-2 rounded-[10px] bg-[#eceff2] p-[3px]"
          >
            {/* Белая подложка переезжает под выбранный вариант. */}
            <span
              aria-hidden
              className={`absolute inset-y-[3px] left-[3px] w-[calc(50%-3px)] rounded-lg bg-white shadow-sm transition-transform duration-base ease-settle ${
                priceFrom ? "translate-x-full" : ""
              }`}
            />
            {seg(false, "Точная")}
            {seg(true, "От")}
          </div>
          <div className="w-40">
            <input
              id="custom-item-price"
              inputMode="numeric"
              autoComplete="off"
              maxLength={PRICE_DIGITS}
              value={price}
              onChange={(event) => setPrice(event.target.value.replace(/\D/g, "").replace(/^0+/, ""))}
              className={`${INPUT} text-right font-bold tabular-nums max-md:text-base`}
            />
          </div>
        </div>
      </div>

      <div>
        <p className={LABEL}>Фото и PDF</p>
        <FileBoard
          items={boardItems(uploads.entries)}
          sortableKeys={uploads.entries.map((entry) => entry.key)}
          onReorder={(keys) => uploads.setEntries((prev) => reorderEntries(prev, keys))}
          onAdd={uploads.add}
          onRemove={uploads.remove}
          onRetry={uploads.retry}
          full={uploads.full}
          error={uploads.error}
          emptyTitle="Добавить фото или PDF"
          emptyHint="Паспорт, спецификация, каталог производителя"
        />
      </div>

      <div className="flex flex-col gap-2">
        {waiting && name.trim() && price ? <FieldError>{waiting}</FieldError> : null}
        <button type="button" disabled={!ready} onClick={done} className={`${BTN_PRIMARY} w-full`}>
          Готово
        </button>
      </div>
    </div>
  );
}
