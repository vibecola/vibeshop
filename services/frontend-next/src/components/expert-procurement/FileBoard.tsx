"use client";

import { useEffect, useRef, useState } from "react";

import { FieldError } from "@/components/cabinet/FieldError";
import { useSortable } from "@/components/cabinet/useSortable";
import { Lightbox } from "@/components/expert-projects/editor/Lightbox";
import { Icon } from "@/components/icons";

import { FileThumb } from "./ui";

export const FILE_ACCEPT =
  "image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif,application/pdf";

/** Плитка доски: сохранённый файл или файл в загрузке. */
export type BoardItem = {
  key: string;
  name: string;
  pdf: boolean;
  /** Миниатюра. */
  thumb: string | null;
  /** Полный файл: фото для просмотра, PDF для ссылки. */
  full: string | null;
  state: "busy" | "failed" | "done";
};

/**
 * Файлы комплектации плиткой: выбрать, бросить из проводника, переставить, открыть
 * фото, повторить упавшую загрузку. Одна доска на мастер (маленькие плитки),
 * страницу проекта и страницу заявки (крупные).
 *
 * Переставлять можно только `sortableKeys` — на страницах это сохранённые файлы,
 * загружающиеся встают в конец и ждут привязки. Первая картинка — обложка проекта и
 * первое, что видит компания, поэтому порядок задаёт человек (перетаскиванием,
 * Alt + стрелка с клавиатуры).
 *
 * Бросить файлы можно на весь блок, а не только на кнопку. Мимо блока брошенный файл
 * браузер открыл бы вместо кабинета, и всё введённое пропало бы, поэтому, пока доска
 * на экране, такой бросок гасится.
 */
export function FileBoard({
  items,
  sortableKeys,
  onReorder,
  onAdd,
  onRemove,
  onRetry,
  full,
  disabled = false,
  error,
  size = "small",
  emptyTitle = "Фото и PDF",
  emptyHint,
  bare = false,
}: {
  items: BoardItem[];
  sortableKeys: string[];
  onReorder: (keys: string[]) => void;
  onAdd?: (list: FileList | null) => void;
  onRemove?: (key: string) => void;
  onRetry?: (key: string) => void;
  full: boolean;
  disabled?: boolean;
  error?: string | null;
  size?: "small" | "large";
  emptyTitle?: string;
  emptyHint?: string;
  /** Без пунктирной рамки и полей: второстепенный блок, где рамка весит больше содержимого. */
  bare?: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const depth = useRef(0);
  const [viewing, setViewing] = useState<number | null>(null);
  const sortable = useSortable(
    sortableKeys,
    onReorder,
    !disabled && sortableKeys.length > 1,
  );
  const byKey = new Map(items.map((item) => [item.key, item]));
  const rest = items.filter((item) => !sortableKeys.includes(item.key));
  const shown = [
    ...sortable.order.flatMap((key) => byKey.get(key) ?? []),
    ...rest,
  ];
  const photos = shown.flatMap((item) =>
    !item.pdf && item.full ? [item.full] : [],
  );

  useEffect(() => {
    if (!onAdd) return;
    const carriesFiles = (event: DragEvent) =>
      event.dataTransfer?.types.includes("Files") ?? false;
    const swallow = (event: DragEvent) => {
      if (carriesFiles(event)) event.preventDefault();
    };
    window.addEventListener("dragover", swallow);
    window.addEventListener("drop", swallow);
    return () => {
      window.removeEventListener("dragover", swallow);
      window.removeEventListener("drop", swallow);
    };
  }, [onAdd]);

  const canDrop = Boolean(onAdd) && !disabled && !full;
  const pick = () => input.current?.click();
  const large = size === "large";

  const tiles = shown.map((item) => {
    const movable = sortableKeys.includes(item.key);
    return (
      <FileThumb
        key={item.key}
        src={item.thumb}
        name={item.name}
        pdf={item.pdf}
        size={size}
        busy={item.state === "busy"}
        failed={item.state === "failed"}
        href={
          item.pdf && item.state === "done" && item.full ? item.full : undefined
        }
        onOpen={
          item.pdf || !item.full || item.state === "failed"
            ? undefined
            : () => setViewing(photos.indexOf(item.full ?? ""))
        }
        onRetry={
          item.state === "failed" && onRetry
            ? () => onRetry(item.key)
            : undefined
        }
        onRemove={
          onRemove && !disabled && item.state !== "busy"
            ? () => onRemove(item.key)
            : undefined
        }
        sortable={
          movable && !disabled && sortableKeys.length > 1
            ? sortable.itemProps(item.key)
            : undefined
        }
        dragging={sortable.draggingId === item.key}
      />
    );
  });

  return (
    <div
      onDragEnter={(event) => {
        if (!canDrop || !event.dataTransfer.types.includes("Files")) return;
        depth.current += 1;
        setOver(true);
      }}
      onDragLeave={() => {
        depth.current = Math.max(0, depth.current - 1);
        if (depth.current === 0) setOver(false);
      }}
      onDragOver={(event) => {
        if (!canDrop) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "copy";
      }}
      onDrop={(event) => {
        event.preventDefault();
        depth.current = 0;
        setOver(false);
        if (canDrop) onAdd?.(event.dataTransfer.files);
      }}
      className={`rounded-xl transition-colors duration-fast ease-out ${
        onAdd && !bare
          ? `border border-dashed p-2 ${over ? "border-primary bg-primary/5" : "border-gray-300"}`
          : over
            ? "bg-primary/5"
            : ""
      }`}
    >
      {onAdd ? (
        <input
          ref={input}
          type="file"
          multiple
          hidden
          accept={FILE_ACCEPT}
          onChange={(event) => {
            onAdd(event.target.files);
            event.target.value = "";
          }}
        />
      ) : null}
      {items.length === 0 && onAdd ? (
        <button
          type="button"
          onClick={pick}
          disabled={disabled}
          className="flex w-full items-center gap-3 rounded-lg p-2 text-left text-neutral-text-secondary transition-colors disabled:opacity-50 md:hover:text-primary"
        >
          <Icon name="image" className="shrink-0 text-xl" />
          <span className="min-w-0">
            <span className="block text-sm font-bold text-neutral-text">
              {over ? "Отпустите, чтобы добавить" : emptyTitle}
            </span>
            {emptyHint ? (
              <span className="block text-xs">{emptyHint}</span>
            ) : null}
          </span>
        </button>
      ) : (
        <div
          ref={sortable.containerRef}
          className={
            large
              ? "relative grid grid-cols-3 gap-2 sm:grid-cols-4 md:gap-3"
              : "relative flex flex-wrap gap-2"
          }
        >
          {tiles}
          {onAdd && !full ? (
            <button
              type="button"
              onClick={pick}
              disabled={disabled}
              aria-label="Добавить файлы"
              className={`flex items-center justify-center transition-colors duration-fast ease-out disabled:opacity-50 ${
                large
                  ? "aspect-[4/3] w-full rounded-xl"
                  : "h-[72px] w-24 rounded-[10px]"
              } ${over ? "bg-primary/10 text-primary" : "bg-[#f0f2f4] text-neutral-text-secondary md:hover:text-primary"}`}
            >
              <Icon name="add" className="text-2xl" />
            </button>
          ) : null}
        </div>
      )}
      {error ? <FieldError>{error}</FieldError> : null}
      <Lightbox
        state={viewing === null ? null : { images: photos, index: viewing }}
        onIndexChange={setViewing}
        onClose={() => setViewing(null)}
      />
    </div>
  );
}
