"use client";

import { useState } from "react";

import type { ProjectFile, UploadedFile } from "@/lib/procurement";

import { FileBoard } from "./FileBoard";
import {
  boardItems,
  entryFromSaved,
  reorderEntries,
  useUploads,
} from "./useUploads";

type DraftApi = {
  limit: number;
  /** «в проекте» — для текста отказа. */
  where: string;
  attach: (files: UploadedFile[]) => Promise<ProjectFile[]>;
  remove: (file: ProjectFile) => Promise<void>;
  reorder: (ids: number[]) => Promise<ProjectFile[]>;
  /** Новый список файлов на сервере — после каждого шага сохранения. */
  onSaved: (files: ProjectFile[]) => void;
};

const savedKey = (file: ProjectFile) => `s${file.id}`;

/**
 * Файлы страницы проекта как черновик формы, как в проектах портфолио:
 * новый файл сразу уходит в хранилище, но к проекту не привязан; убранный и
 * переставленные лежат только здесь. Всё вместе применяет кнопка в полосе снизу,
 * «Отменить» возвращает то, что на сервере. Передумать можно до сохранения:
 * компании не увидят фото, которое убрали через минуту.
 *
 * Список с сервера, пришедший без правок в черновике (перечитали проект по сигналу),
 * подменяет плитки; при правках черновик остаётся как есть.
 */
export function useFilesDraft(files: ProjectFile[], api: DraftApi) {
  const uploads = useUploads({ limit: api.limit, where: api.where });
  const { entries, setEntries, setError } = uploads;
  const [saving, setSaving] = useState(false);
  const [base, setBase] = useState<{ sig: string | null; keys: string[] }>({
    sig: null,
    keys: [],
  });

  const sig = files
    .map((file) => `${file.id}:${file.url}:${file.thumbnail_url ?? ""}`)
    .join("|");
  const keys = entries.map((entry) => entry.key);
  const dirty = keys.join() !== base.keys.join();
  // Подстройка под новый список прямо в отрисовке: эффект показал бы один кадр
  // пустой доски и мигнувшую полосу «Сохранить».
  if (base.sig !== sig) {
    setBase({ sig, keys: files.map(savedKey) });
    if (!dirty) setEntries(files.map(entryFromSaved));
  }

  function reset() {
    setError(null);
    setEntries(files.map(entryFromSaved));
    setBase({ sig, keys: files.map(savedKey) });
  }

  async function save() {
    if (uploads.busy) {
      setError("Дождитесь, пока файлы загрузятся");
      return;
    }
    if (uploads.failed) {
      setError("Не все файлы загрузились: повторите или уберите их");
      return;
    }
    setError(null);
    setSaving(true);
    let current = files;
    try {
      // Сначала убрать: лимит считается по строкам на сервере, и замена одного
      // фото другим при полном списке иначе упёрлась бы в него.
      const kept = new Set(
        entries.flatMap((entry) => (entry.saved ? [entry.saved.id] : [])),
      );
      for (const file of files.filter((item) => !kept.has(item.id))) {
        await api.remove(file);
        current = current.filter((item) => item.id !== file.id);
        api.onSaved(current);
      }
      const fresh = entries.filter((entry) => !entry.saved && entry.uploaded);
      if (fresh.length > 0) {
        current = await api.attach(
          fresh.map((entry) => entry.uploaded as UploadedFile),
        );
        api.onSaved(current);
      }
      // Новым файлам сервер дал id: находим их по адресу, порядок — как на доске.
      const byUrl = new Map(current.map((file) => [file.url, file.id]));
      const wanted = entries.flatMap((entry) => {
        const id =
          entry.saved?.id ??
          (entry.uploaded ? byUrl.get(entry.uploaded.url) : undefined);
        return id === undefined ? [] : [id];
      });
      const order = [
        ...wanted,
        ...current.map((file) => file.id).filter((id) => !wanted.includes(id)),
      ];
      if (order.join() !== current.map((file) => file.id).join()) {
        current = await api.reorder(order);
      }
      api.onSaved(current);
      setEntries(current.map(entryFromSaved));
      setBase((prev) => ({ ...prev, keys: current.map(savedKey) }));
      return true;
    } catch (failure) {
      setError((failure as Error).message);
      return false;
    } finally {
      setSaving(false);
    }
  }

  return { uploads, dirty, saving, save, reset };
}

export type FilesDraft = ReturnType<typeof useFilesDraft>;

/**
 * Фото и планы на странице проекта: крупные плитки. Правки копятся в черновике
 * (`useFilesDraft` у страницы) и сохраняются кнопкой в полосе снизу.
 */
export function MaterialsBlock({
  emptyTitle,
  emptyHint,
  draft,
  editable,
}: {
  emptyTitle: string;
  emptyHint: string;
  draft: FilesDraft;
  editable: boolean;
}) {
  const { uploads, saving } = draft;
  const items = boardItems(uploads.entries);

  if (items.length === 0 && !editable) return null;

  return (
    <FileBoard
        items={items}
        sortableKeys={editable ? items.map((item) => item.key) : []}
        onReorder={(keys) =>
          uploads.setEntries((prev) => reorderEntries(prev, keys))
        }
        onAdd={editable ? uploads.add : undefined}
        onRemove={editable ? uploads.remove : undefined}
        onRetry={uploads.retry}
        full={uploads.full}
        disabled={saving}
        error={uploads.error}
        emptyTitle={emptyTitle}
        emptyHint={emptyHint}
    />
  );
}
