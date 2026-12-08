"use client";

import { useRef, useState, type Dispatch, type SetStateAction } from "react";

import { DELETED_IMAGE_CLASS, DeletedTileOverlay } from "@/components/cabinet/DeletedTileOverlay";
import { useHoldDrag } from "@/components/cabinet/useHoldDrag";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { kept, withDeleted } from "@/lib/pending-delete";
import {
  MAX_PHOTO_MB,
  MAX_PHOTOS,
  normalizeDegrees,
  PHOTO_ACCEPT,
  readLocalCopy,
  unreadableFilesMessage,
  uploadQueued,
  type EditorPhoto,
  type UploadedImage,
} from "@/lib/portfolio-project";

/**
 * Фотографии проекта: загрузка, порядок, обложка, поворот.
 *
 * Отличие от оригинала одно, и оно про сохранность: удалённое фото здесь не
 * уходит с сервера сразу. expert-project.js звал DELETE прямо по нажатию
 * корзины, поэтому «Отмена» возвращала карточку на экран, но не файл в
 * хранилище: список выглядел прежним, а после перезагрузки фотографии не было.
 * Здесь фото помечается и остаётся на своём месте серым, с кнопкой
 * «Восстановить» (`lib/pending-delete`), а удаление применяется вместе с
 * остальными правками — тем же способом, что в редакторе товара. Обложка,
 * счётчик и лимит считаются по живым фото; серое не переставляется и целью
 * переноса не бывает.
 *
 * Поворот копится в состоянии и уезжает на сервер числом градусов: развернуть
 * картинку в браузере значит перекодировать её и терять качество на каждом
 * нажатии.
 *
 * **Порядок меняется удержанием плитки** (`useHoldDrag`), а не через
 * `draggable="true"`. Событий HTML5-переноса на телефоне нет вовсе: плитки не
 * двигались, и выяснить это можно было только попробовав пальцем. Жест и его
 * разметка те же, что у фото товара (`components/product/PhotoUploader`): два
 * редактора кабинета не могут по-разному отвечать на вопрос «как переставить
 * плитку». Место назначения ищется под пальцем, а не считается делением сдвига
 * на шаг: плитки стоят сеткой, «на строку выше» в ней ничего не значит, а число
 * колонок меняется с шириной экрана.
 *
 * `touch-none` на плитке стоит заранее, а не после подъёма: жест разбирается
 * только с тем касанием, которому браузер ещё не отдал прокрутку, а решение об
 * этом принимается в начале касания и позже не пересматривается. Цена известна:
 * пальцем по самим плиткам страница не прокручивается, прокрутка живёт на
 * отступах вокруг сетки.
 *
 * Перетаскивание файлов из папки осталось HTML5-переносом и живёт на самой
 * секции: это про широкий экран, где файлам есть откуда взяться.
 */

type Props = {
  photos: EditorPhoto[];
  onChange: Dispatch<SetStateAction<EditorPhoto[]>>;
  onZoom: (index: number) => void;
  /**
   * Загрузка файла сразу после выбора, без привязки к проекту. Своя у
   * кабинета и у админки: ручки у них разные, порядок один.
   */
  onUpload: (file: File) => Promise<UploadedImage>;
};

export function PhotosSection({ photos, onChange, onZoom, onUpload }: Props) {
  const showToast = useToast();
  const inputRef = useRef<HTMLInputElement>(null);
  const [fileDragOver, setFileDragOver] = useState(false);

  const tileRefs = useRef<(HTMLDivElement | null)[]>([]);
  const [drag, setDrag] = useState<{ to: number; dx: number; dy: number }>({
    to: -1,
    dx: 0,
    dy: 0,
  });

  const liveCount = kept(photos).length;
  const coverIndex = photos.findIndex((photo) => !photo.deleted);

  async function addFiles(files: FileList | File[] | null) {
    if (!files) return;
    const list = Array.from(files).filter((file) => file.type.startsWith("image/"));
    if (!list.length) return;

    const remaining = MAX_PHOTOS - liveCount;
    if (remaining <= 0) {
      showToast(`Достигнут предел: ${MAX_PHOTOS} фотографий`, "warning");
      return;
    }

    const sized: File[] = [];
    for (const file of list.slice(0, remaining)) {
      if (file.size > MAX_PHOTO_MB * 1024 * 1024) {
        showToast(`${file.name}: макс. ${MAX_PHOTO_MB} МБ`, "error");
        continue;
      }
      sized.push(file);
    }
    if (list.length > remaining) {
      showToast(`Добавлены не все файлы: предел ${MAX_PHOTOS} фотографий`, "warning");
    }

    const copies = await Promise.all(sized.map(readLocalCopy));
    const unreadable = sized.filter((_, index) => !copies[index]).map((file) => file.name);
    if (unreadable.length) showToast(unreadableFilesMessage(unreadable), "error");

    const accepted: EditorPhoto[] = copies
      .filter((copy): copy is File => copy !== null)
      .map((file) => ({
        url: URL.createObjectURL(file),
        file,
        rotation: 0,
        uploading: true,
      }));
    if (!accepted.length) return;
    // Чтение асинхронное: за это время форма могла измениться, поэтому
    // добавляем к свежему списку, а не к тому, что был при выборе.
    onChange((prev) => [...prev, ...accepted]);
    void uploadQueued(
      accepted.map((photo) => photo.file as File),
      uploadOne,
    );
  }

  /** Правка одного фото по его файлу: индексы за время загрузки могли сдвинуться. */
  function patchByFile(file: File, patch: Partial<EditorPhoto>) {
    onChange((prev) => prev.map((photo) => (photo.file === file ? { ...photo, ...patch } : photo)));
  }

  async function uploadOne(file: File) {
    patchByFile(file, { uploading: true, uploadError: undefined });
    try {
      const uploaded = await onUpload(file);
      patchByFile(file, { uploading: false, uploaded });
    } catch (error) {
      patchByFile(file, {
        uploading: false,
        uploadError: error instanceof Error ? error.message : "Не удалось загрузить фото",
      });
    }
  }

  function removeAt(index: number) {
    // Blob не отзываем: фото ещё можно восстановить. Отзовёт его сохранение.
    onChange(withDeleted(photos, index, true));
  }

  function restoreAt(index: number) {
    if (liveCount >= MAX_PHOTOS) {
      showToast(`Достигнут предел: ${MAX_PHOTOS} фотографий`, "warning");
      return;
    }
    onChange(withDeleted(photos, index, false));
  }

  function makeCover(index: number) {
    const next = [...photos];
    const [item] = next.splice(index, 1);
    next.unshift(item);
    onChange(next);
  }

  function rotate(index: number) {
    onChange(
      photos.map((photo, i) =>
        i === index ? { ...photo, rotation: photo.rotation + 90 } : photo,
      ),
    );
  }

  function moveTo(from: number, to: number) {
    if (to < 0 || to >= photos.length || from === to) return;
    const next = [...photos];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    onChange(next);
  }

  const { dragIndex, begin } = useHoldDrag({
    onLift: () => setDrag({ to: -1, dx: 0, dy: 0 }),
    onMove: (from, delta, point) => {
      // Место назначения — плитка под пальцем. Поднятая в поиске не участвует:
      // она уехала под палец и накрыла бы собой любую цель. Хвост списка ссылок
      // переживает удаление фото, поэтому индекс сверяется с длиной.
      let to = -1;
      tileRefs.current.forEach((node, index) => {
        if (!node || index === from || index >= photos.length) return;
        if (photos[index].deleted) return;
        const rect = node.getBoundingClientRect();
        if (
          point.x >= rect.left &&
          point.x <= rect.right &&
          point.y >= rect.top &&
          point.y <= rect.bottom
        ) {
          to = index;
        }
      });
      setDrag((prev) =>
        prev.to === to && prev.dx === delta.x && prev.dy === delta.y
          ? prev
          : { to, dx: delta.x, dy: delta.y },
      );
    },
    onDrop: (from) => {
      if (drag.to >= 0) moveTo(from, drag.to);
      setDrag({ to: -1, dx: 0, dy: 0 });
    },
    onCancel: () => setDrag({ to: -1, dx: 0, dy: 0 }),
  });

  const dragging = dragIndex >= 0;

  return (
    <section
      // Якорь для «добавьте хотя бы одно фото» из полосы публикации.
      id="project-photos"
      tabIndex={-1}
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
            <Icon name="photo_library" className="text-[22px] text-primary" />
            Фотографии
          </h2>
          <p className="mt-1 text-xs text-gray-400">
            Первое фото становится обложкой проекта. Удерживайте фото, чтобы
            переставить. До {MAX_PHOTOS} фотографий, макс. {MAX_PHOTO_MB} МБ
            каждое.
          </p>
        </div>
        <span className="shrink-0 text-xs font-semibold text-gray-400">
          {liveCount} / {MAX_PHOTOS}
        </span>
      </div>

      <input
        ref={inputRef}
        type="file"
        accept={PHOTO_ACCEPT}
        multiple
        className="hidden"
        onChange={(event) => {
          addFiles(event.target.files);
          // Сброс значения: без него повторный выбор того же файла не даёт
          // события change, и фото «не добавляется» без всякой ошибки.
          event.target.value = "";
        }}
      />

      <div
        className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4"
        style={dragging ? { touchAction: "none", userSelect: "none" } : undefined}
      >
        {liveCount < MAX_PHOTOS ? (
          <button
            type="button"
            onClick={() => inputRef.current?.click()}
            className="group flex aspect-square flex-col items-center justify-center rounded-xl border-2 border-dashed border-gray-300 bg-gray-50 transition-all hover:border-primary hover:bg-primary/5 dark:border-gray-600 dark:bg-gray-800/50 dark:hover:border-primary"
          >
            <Icon
              name="add_photo_alternate"
              className="mb-1.5 text-[32px] text-gray-400 transition-colors group-hover:text-primary"
            />
            <span className="text-xs font-medium text-gray-500 transition-colors group-hover:text-primary">
              Загрузить
            </span>
          </button>
        ) : null}

        {photos.map((photo, index) => {
          const isCover = index === coverIndex;
          const rotation = normalizeDegrees(photo.rotation);
          const lifted = dragIndex === index;
          const isTarget = dragging && !lifted && drag.to === index;
          return (
            <div
              key={photo.id ?? photo.url}
              ref={(node) => {
                tileRefs.current[index] = node;
              }}
              onPointerDown={(event) => {
                // Нажатие по кнопке на плитке — это кнопка, а не захват.
                if ((event.target as HTMLElement | null)?.closest?.("button")) return;
                if (photo.deleted) return;
                begin(event, index, event.pointerType === "mouse");
              }}
              style={
                lifted
                  ? {
                      transform: `translate(${drag.dx}px, ${drag.dy}px) scale(1.05)`,
                      zIndex: 20,
                    }
                  : undefined
              }
              className={`group relative aspect-square touch-none overflow-hidden rounded-xl border-2 select-none ${
                photo.deleted ? "border-dashed border-gray-300 dark:border-gray-600" : "cursor-grab active:cursor-grabbing"
              } ${
                lifted
                  ? "border-primary shadow-[0_12px_28px_rgba(17,20,24,.22)]"
                  : isTarget
                    ? "border-primary ring-2 ring-primary"
                    : isCover
                      ? "border-primary/40"
                      : photo.deleted
                        ? ""
                        : "border-transparent"
              }`}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={photo.url}
                alt={`Фото ${index + 1}`}
                draggable={false}
                style={{ transform: `rotate(${rotation}deg)` }}
                className={`pointer-events-none h-full w-full object-cover ${
                  photo.deleted ? DELETED_IMAGE_CLASS : ""
                }`}
              />

              {photo.deleted ? (
                <DeletedTileOverlay onRestore={() => restoreAt(index)} />
              ) : (
                <>
                  {isCover ? (
                    <div className="pointer-events-none absolute left-1.5 top-1.5 rounded bg-primary px-2 py-0.5 text-[10px] font-bold text-white shadow-sm">
                      ОБЛОЖКА
                    </div>
                  ) : null}

                  <div className="absolute right-1.5 top-1.5 flex items-center gap-1.5">
                    <button
                      type="button"
                      title="Увеличить" aria-label="Увеличить"
                      onClick={() => onZoom(index)}
                      className="flex size-10 items-center justify-center rounded-full bg-black/60 text-white shadow-sm transition-colors hover:bg-black/80 md:size-8"
                    >
                      <Icon name="zoom_in" className="text-base" />
                    </button>
                    <button
                      type="button"
                      title="Повернуть вправо" aria-label="Повернуть вправо"
                      onClick={() => rotate(index)}
                      className="flex size-10 items-center justify-center rounded-full bg-black/60 text-white shadow-sm transition-colors hover:bg-black/80 md:size-8"
                    >
                      <Icon name="rotate_right" className="text-base" />
                    </button>
                    <button
                      type="button"
                      title="Удалить" aria-label="Удалить"
                      onClick={() => removeAt(index)}
                      className="ml-2 flex size-10 items-center justify-center rounded-full bg-red-500 text-white shadow-sm transition-colors hover:bg-red-600 md:size-8"
                    >
                      <Icon name="delete" className="text-base" />
                    </button>
                  </div>

                  {!isCover ? (
                    <button
                      type="button"
                      title="Сделать обложкой" aria-label="Сделать обложкой"
                      onClick={() => makeCover(index)}
                      className="absolute bottom-1.5 left-1.5 flex size-8 items-center justify-center rounded-full bg-white/90 text-gray-800 shadow-sm transition-colors hover:bg-white"
                    >
                      <Icon name="star" className="text-base" />
                    </button>
                  ) : null}

                  {photo.file ? (
                    <span className="pointer-events-none absolute bottom-1.5 right-1.5 rounded bg-black/70 px-1.5 py-0.5 text-[10px] font-bold text-amber-300 ring-1 ring-amber-400/50">
                      НОВОЕ
                    </span>
                  ) : null}

                  {photo.uploading ? (
                    <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-1.5 bg-black/45 text-white">
                      <Icon name="progress_activity" className="animate-spin text-[28px]" />
                      <span className="text-xs font-semibold">Загрузка…</span>
                    </div>
                  ) : null}

                  {photo.uploadError ? (
                    <div
                      title={photo.uploadError}
                      className="absolute inset-x-0 bottom-0 flex flex-col items-center gap-1.5 bg-red-600/90 px-2 py-2 text-center text-white"
                    >
                      <span className="flex items-center gap-1 text-xs font-semibold">
                        <Icon name="warning" className="text-sm" />
                        Не загрузилось
                      </span>
                      <button
                        type="button"
                        onClick={() => void uploadOne(photo.file as File)}
                        className="flex items-center gap-1 rounded-full bg-white px-3 py-1 text-xs font-semibold text-red-700 transition-colors hover:bg-red-50"
                      >
                        <Icon name="refresh" className="text-sm" />
                        Повторить
                      </button>
                    </div>
                  ) : null}
                </>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
