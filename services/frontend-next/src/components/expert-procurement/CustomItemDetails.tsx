"use client";

import { useState } from "react";

import { Lightbox } from "@/components/expert-projects/editor/Lightbox";
import { Icon } from "@/components/icons";
import type { OfferItemFile } from "@/lib/procurement";

import { FileBoard } from "./FileBoard";

const CLAMP_FROM = 180;

/** Первое фото своей заявки — её обложка; та же, что `image_url` с сервера. */
export function coverOf(files: OfferItemFile[]): OfferItemFile | null {
  return files.find((file) => file.kind === "image") ?? null;
}

/**
 * Обложка своей заявки слева в строке. Нажатие открывает все её фото поверх
 * страницы, начиная с обложки; без фото — заглушка без действия.
 */
export function CustomCover({
  files,
  className,
}: {
  files: OfferItemFile[];
  className: string;
}) {
  const [viewing, setViewing] = useState<number | null>(null);
  const photos = files
    .filter((file) => file.kind === "image")
    .map((file) => file.url);
  const cover = coverOf(files);

  return (
    <>
      {cover ? (
        <button
          type="button"
          onClick={() => setViewing(0)}
          aria-label="Открыть фото"
          className={`${className} overflow-hidden`}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={cover.thumbnail_url ?? cover.url}
            alt=""
            loading="lazy"
            className="size-full object-contain"
          />
        </button>
      ) : (
        <span
          className={`${className} flex items-center justify-center text-neutral-text-secondary`}
        >
          <Icon name="image" className="text-2xl" />
        </span>
      )}
      <Lightbox
        state={viewing === null ? null : { images: photos, index: viewing }}
        onIndexChange={setViewing}
        onClose={() => setViewing(null)}
      />
    </>
  );
}

/**
 * Описание и файлы своей заявки предложения (товара нет в каталоге). Обложка уже
 * стоит слева (`CustomCover`), поэтому здесь остальные фото и PDF. Фото открываются
 * поверх страницы, PDF — ссылкой. Длинное описание свёрнуто до трёх строк.
 */
export function CustomItemDetails({
  description,
  files,
}: {
  description: string | null;
  files: OfferItemFile[];
}) {
  const [open, setOpen] = useState(false);
  const long =
    (description?.length ?? 0) > CLAMP_FROM ||
    (description?.split("\n").length ?? 0) > 3;
  const cover = coverOf(files);
  const rest = files.filter((file) => file !== cover);

  if (!description && rest.length === 0) return null;
  return (
    <div className="mt-1.5 flex flex-col gap-2">
      {description ? (
        <div>
          <p
            className={`whitespace-pre-line text-[13px] leading-snug text-neutral-text ${
              long && !open ? "line-clamp-3" : ""
            }`}
          >
            {description}
          </p>
          {long ? (
            <button
              type="button"
              onClick={() => setOpen((value) => !value)}
              className="mt-0.5 text-[13px] font-bold text-primary md:hover:text-primary-dark"
            >
              {open ? "Свернуть" : "Читать полностью"}
            </button>
          ) : null}
        </div>
      ) : null}
      {rest.length > 0 ? (
        <FileBoard
          items={rest.map((file) => ({
            key: file.url,
            name: file.original_name,
            pdf: file.kind === "pdf",
            thumb:
              file.thumbnail_url ?? (file.kind === "pdf" ? null : file.url),
            full: file.url,
            state: "done" as const,
          }))}
          sortableKeys={[]}
          onReorder={() => {}}
          full
        />
      ) : null}
    </div>
  );
}
