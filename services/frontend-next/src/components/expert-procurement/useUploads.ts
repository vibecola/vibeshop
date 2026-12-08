"use client";

import { useEffect, useRef, useState } from "react";

import { normalizeImageOrientation } from "@/lib/image-orientation";
import {
  uploadProcurementImage,
  uploadProcurementPdf,
  type PdfProgress,
  type ProjectFile,
  type UploadedFile,
} from "@/lib/procurement";
import { fileRefusal, isPdf } from "@/lib/procurement-logic";

import type { BoardItem } from "./FileBoard";

/**
 * Файл, который грузится сразу при выборе — как фото проектов портфолио.
 *
 * `uploaded` — файл уже в хранилище, но ни к чему не привязан; `saved` — у него есть
 * строка на сервере (проект или заявка его прислали). Ключ не меняется по ходу:
 * миниатюра не пересоздаётся и не моргает.
 */
export type UploadEntry = {
  key: string;
  name: string;
  pdf: boolean;
  /** Своё превью выбранного файла, пока картинка из хранилища не нужна. */
  preview: string | null;
  /** Для повтора; у файла, пришедшего с сервера, его нет. */
  file: File | null;
  progress: PdfProgress;
  state: "busy" | "failed" | "done";
  uploaded: UploadedFile | null;
  saved: ProjectFile | null;
};

export function entryFromSaved(file: ProjectFile): UploadEntry {
  return {
    key: `s${file.id}`,
    name: file.original_name,
    pdf: file.kind === "pdf",
    preview: null,
    file: null,
    progress: {},
    state: "done",
    uploaded: { url: file.url, thumbnail_url: file.thumbnail_url, kind: file.kind, original_name: file.original_name },
    saved: file,
  };
}

/** Плитки доски по списку загрузок. */
export function boardItems(entries: UploadEntry[]): BoardItem[] {
  return entries.map((entry) => ({
    key: entry.key,
    name: entry.name,
    pdf: entry.pdf,
    thumb: entry.preview ?? entry.uploaded?.thumbnail_url ?? entry.uploaded?.url ?? null,
    full: entry.preview ?? entry.uploaded?.url ?? null,
    state: entry.state,
  }));
}

export function reorderEntries(entries: UploadEntry[], keys: string[]): UploadEntry[] {
  return keys.flatMap((key) => entries.filter((item) => item.key === key));
}

function errorText(error: unknown): string {
  return (error as Error)?.message || "Не получилось. Попробуйте ещё раз.";
}

type Options = {
  /** Сколько файлов помещается в списке, сохранённые вместе с новыми. */
  limit: number;
  /** «в проекте», «в заявке» — для текста отказа. */
  where: string;
  /** Куда грузить: по умолчанию маршруты дизайнера, компания передаёт свои. */
  base?: string;
};

/**
 * Список файлов формы. Новый файл грузится в хранилище сразу при выборе, а
 * привязывается, когда форму сохраняют: в мастере — на «Далее» и при отправке, на
 * страницах проекта и заявки — кнопкой в полосе снизу (`useFilesDraft`).
 */
export function useUploads(options: Options) {
  const [entries, setEntries] = useState<UploadEntry[]>([]);
  const [error, setError] = useState<string | null>(null);
  const nextKey = useRef(1);
  // Свежие колбэки для загрузок, начатых несколько отрисовок назад.
  const latest = useRef(options);
  useEffect(() => {
    latest.current = options;
  });

  // Адреса превью живут до выгрузки экрана: снятые раньше сломали бы миниатюры
  // на шаге назад и в уже добавленной заявке мастера.
  const previews = useRef(new Set<string>());
  useEffect(() => {
    const urls = previews.current;
    return () => urls.forEach((url) => URL.revokeObjectURL(url));
  }, []);

  function patch(key: string, change: Partial<UploadEntry>) {
    setEntries((prev) => prev.map((item) => (item.key === key ? { ...item, ...change } : item)));
  }

  async function run(entry: UploadEntry) {
    patch(entry.key, { state: "busy" });
    let uploaded = entry.uploaded;
    try {
      if (!uploaded && entry.file) {
        uploaded = entry.pdf
          ? await uploadProcurementPdf(entry.file, entry.progress, latest.current.base)
          : await uploadProcurementImage(await normalizeImageOrientation(entry.file), latest.current.base);
      }
      if (!uploaded) return;
      patch(entry.key, { state: "done", uploaded });
    } catch (failure) {
      patch(entry.key, { state: "failed", uploaded });
      setError(`${entry.name}: ${errorText(failure)}`);
    }
  }

  function add(list: FileList | File[] | null) {
    if (!list) return;
    setError(null);
    const { limit, where } = latest.current;
    const added: UploadEntry[] = [];
    let total = entries.length;
    for (const file of Array.from(list)) {
      const refusal = fileRefusal(file, total, limit, where);
      if (refusal) {
        setError(refusal);
        continue;
      }
      total += 1;
      const pdf = isPdf(file);
      const preview = pdf ? null : URL.createObjectURL(file);
      if (preview) previews.current.add(preview);
      added.push({
        key: `u${nextKey.current++}`,
        name: file.name,
        pdf,
        preview,
        file,
        progress: {},
        state: "busy",
        uploaded: null,
        saved: null,
      });
    }
    if (added.length === 0) return;
    setEntries((prev) => [...prev, ...added]);
    // По одному: двадцать фото разом упёрлись бы в частоту на сервере и в канал.
    void (async () => {
      for (const entry of added) await run(entry);
    })();
  }

  function retry(key: string) {
    const entry = entries.find((item) => item.key === key);
    if (!entry || entry.state !== "failed") return;
    setError(null);
    void run(entry);
  }

  function remove(key: string) {
    setEntries((prev) => prev.filter((item) => item.key !== key));
  }

  return {
    entries,
    setEntries,
    error,
    setError,
    add,
    retry,
    remove,
    busy: entries.some((item) => item.state === "busy"),
    failed: entries.some((item) => item.state === "failed"),
    full: entries.length >= options.limit,
  };
}

export type Uploads = ReturnType<typeof useUploads>;
