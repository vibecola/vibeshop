"use client";

import { useRef, useState, type Dispatch, type SetStateAction } from "react";

import { DELETED_IMAGE_CLASS, DeletedTileOverlay } from "@/components/cabinet/DeletedTileOverlay";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { kept, withDeleted } from "@/lib/pending-delete";
import {
  MAX_PLAN_MB,
  MAX_PLANS,
  PLAN_ACCEPT,
  readLocalCopy,
  unreadableFilesMessage,
  uploadQueued,
  type EditorPlan,
  type UploadedPlan,
} from "@/lib/portfolio-project";

/**
 * Планировки: чертежи и планы помещений. Изображения и PDF.
 *
 * PDF показать превью нечем, поэтому у него своя карточка с именем файла и
 * ссылкой «открыть» — превью у сервера появляется не всегда, а рисовать пустой
 * серый квадрат значит показывать человеку, что файл не загрузился.
 *
 * Удаление, как и у фотографий, откладывается до сохранения — по той же
 * причине: «Отмена» должна возвращать состояние целиком, а не наполовину. До
 * сохранения удалённый файл стоит на месте серым, с кнопкой «Восстановить».
 *
 * Файл уезжает на сервер сразу при выборе (`onUpload`), а к проекту
 * привязывается при сохранении, как фото в `PhotosSection`: ошибка видна на
 * плитке с «Повторить», а не после «Опубликовать», и сохранение не ждёт
 * двадцать файлов подряд.
 */

type Props = {
  plans: EditorPlan[];
  onChange: Dispatch<SetStateAction<EditorPlan[]>>;
  onZoom: (plan: EditorPlan) => void;
  /** Загрузка файла сразу после выбора, без привязки к проекту. */
  onUpload: (file: File) => Promise<UploadedPlan>;
};

export function PlansSection({ plans, onChange, onZoom, onUpload }: Props) {
  const showToast = useToast();
  const inputRef = useRef<HTMLInputElement>(null);
  const [fileDragOver, setFileDragOver] = useState(false);
  // Превью, которое не доехало. У части старых планировок миниатюры в
  // хранилище нет вовсе (404), и без этого списка карточка показывала бы
  // сломанную картинку с подписью alt вместо файла, который на самом деле цел.
  const [brokenThumbs, setBrokenThumbs] = useState<string[]>([]);

  const liveCount = kept(plans).length;

  async function addFiles(files: FileList | File[] | null) {
    if (!files) return;
    const list = Array.from(files).filter(
      (file) => file.type.startsWith("image/") || file.type === "application/pdf",
    );
    if (!list.length) return;

    const remaining = MAX_PLANS - liveCount;
    if (remaining <= 0) {
      showToast(`Достигнут предел: ${MAX_PLANS} файлов`, "warning");
      return;
    }

    const sized: File[] = [];
    for (const file of list.slice(0, remaining)) {
      if (file.size > MAX_PLAN_MB * 1024 * 1024) {
        showToast(`${file.name}: макс. ${MAX_PLAN_MB} МБ`, "error");
        continue;
      }
      sized.push(file);
    }

    const copies = await Promise.all(sized.map(readLocalCopy));
    const unreadable = sized.filter((_, index) => !copies[index]).map((file) => file.name);
    if (unreadable.length) showToast(unreadableFilesMessage(unreadable), "error");

    const accepted: EditorPlan[] = copies
      .filter((copy): copy is File => copy !== null)
      .map((file) => {
        const isPdf = file.type === "application/pdf";
        return {
          url: isPdf ? null : URL.createObjectURL(file),
          file,
          isPdf,
          fileName: file.name,
          uploading: true,
        };
      });
    if (!accepted.length) return;
    // Чтение асинхронное: список берётся свежий, а не тот, что был при выборе.
    onChange((prev) => [...prev, ...accepted]);
    void uploadQueued(
      accepted.map((plan) => plan.file as File),
      uploadOne,
    );
  }

  /** Правка одного файла по его `File`: индексы за время загрузки могли сдвинуться. */
  function patchByFile(file: File, patch: Partial<EditorPlan>) {
    onChange((prev) => prev.map((plan) => (plan.file === file ? { ...plan, ...patch } : plan)));
  }

  async function uploadOne(file: File) {
    patchByFile(file, { uploading: true, uploadError: undefined });
    try {
      const uploaded = await onUpload(file);
      patchByFile(file, { uploading: false, uploaded });
    } catch (error) {
      patchByFile(file, {
        uploading: false,
        uploadError: error instanceof Error ? error.message : "Не удалось загрузить файл",
      });
    }
  }

  function removeAt(index: number) {
    // Blob не отзываем: файл ещё можно восстановить. Отзовёт его сохранение.
    onChange(withDeleted(plans, index, true));
  }

  function restoreAt(index: number) {
    if (liveCount >= MAX_PLANS) {
      showToast(`Достигнут предел: ${MAX_PLANS} файлов`, "warning");
      return;
    }
    onChange(withDeleted(plans, index, false));
  }

  return (
    <section
      onDragOver={(event) => {
        if (!event.dataTransfer.types.includes("Files")) return;
        event.preventDefault();
        setFileDragOver(true);
      }}
      onDragLeave={() => setFileDragOver(false)}
      onDrop={(event) => {
        if (!event.dataTransfer.types.includes("Files")) return;
        event.preventDefault();
        setFileDragOver(false);
        addFiles(event.dataTransfer.files);
      }}
      className={`rounded-xl border border-gray-100 bg-white p-5 shadow-sm md:p-8 dark:border-gray-700 dark:bg-[#1a2632] ${
        fileDragOver ? "ring-2 ring-primary ring-offset-2" : ""
      }`}
    >
      <div className="mb-5 flex items-end justify-between gap-4">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-neutral-text dark:text-white">
            <Icon name="architecture" className="text-[22px] text-primary" />
            Планировка
          </h2>
          <p className="mt-1 text-xs text-gray-400">
            Чертежи и планы помещений. Изображения и PDF, до {MAX_PLANS} файлов, макс.{" "}
            {MAX_PLAN_MB} МБ каждый.
          </p>
        </div>
        <span className="shrink-0 text-xs font-semibold text-gray-400">
          {liveCount} / {MAX_PLANS}
        </span>
      </div>

      <input
        ref={inputRef}
        type="file"
        accept={PLAN_ACCEPT}
        multiple
        className="hidden"
        onChange={(event) => {
          addFiles(event.target.files);
          event.target.value = "";
        }}
      />

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4">
        {liveCount < MAX_PLANS ? (
          <button
            type="button"
            onClick={() => inputRef.current?.click()}
            className="group flex aspect-square flex-col items-center justify-center rounded-xl border-2 border-dashed border-gray-300 bg-gray-50 transition-all hover:border-primary hover:bg-primary/5 dark:border-gray-600 dark:bg-gray-800/50 dark:hover:border-primary"
          >
            <Icon
              name="upload_file"
              className="mb-1.5 text-[32px] text-gray-400 transition-colors group-hover:text-primary"
            />
            <span className="text-xs font-medium text-gray-500 transition-colors group-hover:text-primary">
              Загрузить
            </span>
          </button>
        ) : null}

        {plans.map((plan, index) => (
          <div
            key={plan.id ?? plan.fileName + index}
            className={`group relative aspect-square overflow-hidden rounded-xl border border-gray-200 dark:border-gray-700 ${
              plan.deleted ? "border-dashed" : ""
            }`}
          >
            {plan.isPdf || !plan.url || brokenThumbs.includes(plan.url) ? (
              <div
                className={`flex h-full w-full flex-col items-center justify-center gap-2 bg-blue-50 p-3 dark:bg-blue-950/30 ${
                  plan.deleted ? DELETED_IMAGE_CLASS : ""
                }`}
              >
                <Icon
                  name={plan.isPdf ? "picture_as_pdf" : "draft"}
                  className="text-[44px] text-blue-400 dark:text-blue-500"
                />
                <span className="break-all text-center text-xs font-medium leading-tight text-blue-700 dark:text-blue-300">
                  {shorten(plan.fileName)}
                </span>
              </div>
            ) : (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={plan.url}
                alt={`Планировка ${index + 1}`}
                onError={() =>
                  setBrokenThumbs((prev) =>
                    prev.includes(plan.url as string) ? prev : [...prev, plan.url as string],
                  )
                }
                className={`pointer-events-none h-full w-full object-cover ${
                  plan.deleted ? DELETED_IMAGE_CLASS : ""
                }`}
              />
            )}

            {plan.deleted ? (
              <DeletedTileOverlay onRestore={() => restoreAt(index)} />
            ) : null}

            <div
              className={`absolute right-1.5 top-1.5 flex items-center gap-1.5 ${
                plan.deleted ? "hidden" : ""
              }`}
            >
              {plan.isPdf || !plan.url || brokenThumbs.includes(plan.url) ? (
                plan.fileUrl ? (
                  <a
                    href={plan.fileUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    title="Открыть"
                    className="flex size-8 items-center justify-center rounded-full bg-black/60 text-white shadow-sm transition-colors hover:bg-black/80"
                  >
                    <Icon name="open_in_new" className="text-base" />
                  </a>
                ) : null
              ) : (
                <button
                  type="button"
                  title="Увеличить"
                  onClick={() => onZoom(plan)}
                  className="flex size-8 items-center justify-center rounded-full bg-black/60 text-white shadow-sm transition-colors hover:bg-black/80"
                >
                  <Icon name="zoom_in" className="text-base" />
                </button>
              )}
              <button
                type="button"
                title="Удалить"
                onClick={() => removeAt(index)}
                className="flex size-8 items-center justify-center rounded-full bg-red-500 text-white shadow-sm transition-colors hover:bg-red-600"
              >
                <Icon name="delete" className="text-base" />
              </button>
            </div>

            {plan.file && !plan.deleted ? (
              <span className="pointer-events-none absolute bottom-1.5 right-1.5 rounded bg-black/70 px-1.5 py-0.5 text-[10px] font-bold text-amber-300 ring-1 ring-amber-400/50">
                НОВОЕ
              </span>
            ) : null}

            {plan.uploading && !plan.deleted ? (
              <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-1.5 bg-black/45 text-white">
                <Icon name="progress_activity" className="animate-spin text-[28px]" />
                <span className="text-xs font-semibold">Загрузка…</span>
              </div>
            ) : null}

            {plan.uploadError && !plan.deleted ? (
              <div
                title={plan.uploadError}
                className="absolute inset-x-0 bottom-0 flex flex-col items-center gap-1.5 bg-red-600/90 px-2 py-2 text-center text-white"
              >
                <span className="flex items-center gap-1 text-xs font-semibold">
                  <Icon name="warning" className="text-sm" />
                  Не загрузилось
                </span>
                <button
                  type="button"
                  onClick={() => void uploadOne(plan.file as File)}
                  className="flex items-center gap-1 rounded-full bg-white px-3 py-1 text-xs font-semibold text-red-700 transition-colors hover:bg-red-50"
                >
                  <Icon name="refresh" className="text-sm" />
                  Повторить
                </button>
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </section>
  );
}

/** Длинное имя файла в карточку не влезает, а обрезка по CSS съедает расширение. */
function shorten(name: string): string {
  return name.length > 22 ? `${name.slice(0, 19)}...` : name;
}
