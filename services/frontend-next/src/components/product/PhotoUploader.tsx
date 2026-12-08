"use client";

import { useRef, useState } from "react";

import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import { readLocalCopy, unreadableFilesMessage } from "@/lib/portfolio-project";
import { MAX_FILE_MB, MAX_PHOTOS, type UploadedProductImage } from "@/lib/product";

import { DELETED_IMAGE_CLASS, DeletedTileOverlay } from "@/components/cabinet/DeletedTileOverlay";
import { useHoldDrag } from "@/components/cabinet/useHoldDrag";
import { kept, withDeleted } from "@/lib/pending-delete";

/**
 * Фото товара: загрузка, порядок, обложка — порт блока «Фотографии» из
 * edit-product.js, перерисованный под телефон по макетам из канвы.
 *
 * Новый файл живёт в состоянии с blob-адресом. С `onUpload` (редактор
 * товара) он сразу уезжает в бакет: на плитке «Загрузка…», при ошибке
 * «Повторить», а к товару адреса привязывает сохранение: у нового товара id
 * ещё нет, а у существующего человек вправе передумать и нажать «Отмена».
 * Без `onUpload` файл ждёт сохранения (сейчас так не зовёт никто: товар и
 * услуги компании передают его оба).
 * Удалённые помечаются и остаются серыми.
 *
 * Файл читается в память при выборе (`readLocalCopy`): выбранный File — ссылка
 * на диск, и файл «только в облаке» браузер не прочитает уже при отправке.
 *
 * **Крестик на плитке не убирает фото, а делает его серым** — с пометкой
 * «Удалено» и кнопкой «Восстановить» на том же месте (`lib/pending-delete`,
 * NEC-334). До этого здесь была шторка с вопросом, а ещё раньше крестик удалял
 * молча. Серая плитка лучше обоих: вопрос на каждое фото отучает читать
 * вопросы, а исчезнувшую плитку не видно, и промах замечали только после
 * сохранения. Серое фото видно до самого сохранения, и вернуть его — одно
 * нажатие. Обложка, счётчик и лимит считаются по живым фото; серое не
 * переставляется и целью переноса не бывает.
 *
 * **Вход в загрузку разный на телефоне и на широком экране.** На широком это
 * область «перетащите файлы сюда»: файлы там действительно перетаскивают из
 * папки. На телефоне перетаскивать неоткуда, и площадь в 100px под надпись
 * «перетащите» — это две плитки, которых не видно; вместо неё в сетке стоит
 * плитка «Добавить».
 *
 * **Порядок меняется тем же жестом, что у характеристик** (`useHoldDrag`), а не
 * через `draggable="true"`: на телефоне таких событий нет, то есть обложку там
 * нельзя было сменить никак. Отличие от списка одно: место назначения тут не
 * считается делением сдвига на шаг, а ищется под пальцем — плитки стоят сеткой,
 * и «на строку выше» в ней ничего не значит.
 */

export type EditorPhoto = {
  /** Есть только у фото, которое уже на сервере. */
  id?: number;
  url: string;
  /** Есть только у нового, ещё не привязанного к товару файла. */
  file?: File;
  /** Файл едет в бакет (только с `onUpload`). */
  uploading?: boolean;
  /** Файл в бакете: адреса для привязки при сохранении. */
  uploaded?: UploadedProductImage;
  /** Загрузка не удалась: на плитке «Повторить». */
  uploadError?: string;
  /** Помечено к удалению: серое в форме, с сервера уходит при сохранении. */
  deleted?: boolean;
};

type Props = {
  photos: EditorPhoto[];
  onChange: (photos: EditorPhoto[]) => void;
  /**
   * Блок стоит внутри чужой карточки: на телефоне он вставлен в «Основную
   * информацию» сразу за описанием. Своей рамки и своих полей ему там не нужно,
   * вторая рамка внутри первой отнимает у плиток 32px ширины на 390px экрана.
   */
  bare?: boolean;
  /** Заголовок блока. Услуги компании берут этот же блок со своей подписью. */
  title?: string;
  /** Строка под заголовком: где видно обложку. */
  coverHint?: string;
  /**
   * Загрузка файла сразу после выбора. Передают редакторы товара и услуги;
   * без неё файл ждёт сохранения.
   */
  onUpload?: (file: File) => Promise<UploadedProductImage>;
};

// Одновременных загрузок: восемь фото разом забили бы канал человека, а
// сервер всё равно обрабатывает не больше четырёх (`_IMAGE_SEM` в clients/s3).
const UPLOAD_CONCURRENCY = 3;

export function PhotoUploader({
  photos,
  onChange,
  bare = false,
  title = "Фото товара",
  coverHint = "Первое фото — обложка: его видно в каталоге и в поиске.",
  onUpload,
}: Props) {
  const [dragOver, setDragOver] = useState(false);
  const showToast = useToast();

  const tileRefs = useRef<(HTMLDivElement | null)[]>([]);
  const [drag, setDrag] = useState<{ to: number; dx: number; dy: number }>({
    to: -1,
    dx: 0,
    dy: 0,
  });

  const liveCount = kept(photos).length;
  const coverIndex = photos.findIndex((photo) => !photo.deleted);

  // Последний список, который мы отдали наверх. Чтение файлов и загрузки
  // асинхронные, а `onChange` принимает готовый список, а не функцию: правка
  // по старому `photos` из замыкания стёрла бы соседнюю, пришедшую в тот же
  // такт. Рендер перезаписывает ссылку тем, что родитель правда сохранил.
  const latestRef = useRef(photos);
  latestRef.current = photos;

  function commit(next: EditorPhoto[]) {
    latestRef.current = next;
    onChange(next);
  }

  async function addFiles(files: FileList | null) {
    if (!files || files.length === 0) return;
    // FileList живёт вместе с полем, а поле сбрасывается сразу после события.
    const list = Array.from(files);

    const remaining = MAX_PHOTOS - liveCount;
    if (remaining <= 0) {
      showToast(`Достигнут лимит фотографий (${MAX_PHOTOS} шт)`, "warning");
      return;
    }

    const sized: File[] = [];
    for (const file of list.slice(0, remaining)) {
      if (file.size > MAX_FILE_MB * 1024 * 1024) {
        showToast(`Файл «${file.name}» превышает ${MAX_FILE_MB} МБ`, "warning");
        continue;
      }
      sized.push(file);
    }

    const copies = await Promise.all(sized.map(readLocalCopy));
    const unreadable = sized.filter((_, index) => !copies[index]).map((file) => file.name);
    if (unreadable.length) showToast(unreadableFilesMessage(unreadable), "error");

    const accepted: EditorPhoto[] = copies
      .filter((copy): copy is File => copy !== null)
      .map((file) => ({ url: URL.createObjectURL(file), file, uploading: !!onUpload }));
    if (!accepted.length) return;
    // Чтение асинхронное: добавляем к свежему списку, а не к тому, что был при выборе.
    commit([...latestRef.current, ...accepted]);
    if (onUpload) void uploadAll(accepted.map((photo) => photo.file as File), onUpload);
  }

  /** Правка одного фото по его файлу: индексы за время загрузки могли сдвинуться. */
  function patchByFile(file: File, patch: Partial<EditorPhoto>) {
    const current = latestRef.current;
    // Форму откатили или сохранили, пока файл ехал: плитки уже нет.
    if (!current.some((photo) => photo.file === file)) return;
    commit(current.map((photo) => (photo.file === file ? { ...photo, ...patch } : photo)));
  }

  async function uploadOne(file: File, upload: (file: File) => Promise<UploadedProductImage>) {
    patchByFile(file, { uploading: true, uploadError: undefined });
    try {
      const uploaded = await upload(file);
      patchByFile(file, { uploading: false, uploaded });
    } catch (error) {
      patchByFile(file, {
        uploading: false,
        uploadError: error instanceof Error ? error.message : "Не удалось загрузить фото",
      });
    }
  }

  async function uploadAll(files: File[], upload: (file: File) => Promise<UploadedProductImage>) {
    const queue = [...files];
    const worker = async () => {
      for (let file = queue.shift(); file; file = queue.shift()) await uploadOne(file, upload);
    };
    await Promise.all(Array.from({ length: Math.min(UPLOAD_CONCURRENCY, queue.length) }, worker));
  }

  function remove(index: number) {
    // Blob не отзываем: фото ещё можно восстановить. Отзовёт его сохранение.
    commit(withDeleted(photos, index, true));
  }

  function restore(index: number) {
    if (liveCount >= MAX_PHOTOS) {
      showToast(`Достигнут лимит фотографий (${MAX_PHOTOS} шт)`, "warning");
      return;
    }
    commit(withDeleted(photos, index, false));
  }

  function makeCover(index: number) {
    const next = [...photos];
    const [item] = next.splice(index, 1);
    next.unshift(item);
    commit(next);
  }

  function moveTo(from: number, to: number) {
    if (to < 0 || to >= photos.length || from === to) return;
    const next = [...photos];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    commit(next);
  }

  const { dragIndex, begin } = useHoldDrag({
    onLift: () => setDrag({ to: -1, dx: 0, dy: 0 }),
    onMove: (from, delta, point) => {
      // Место назначения — плитка под пальцем. Считать его сдвигом нельзя:
      // в сетке шаг по горизонтали и по вертикали разный, а число колонок
      // меняется с шириной экрана. Поднятая плитка в поиске не участвует: она
      // уехала под палец и накрыла бы собой любую цель.
      let to = -1;
      tileRefs.current.forEach((node, index) => {
        if (!node || index === from || photos[index]?.deleted) return;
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

  // Вставленный в чужую карточку блок — такой же подраздел, как «Статус и
  // доступность» рядом: черта сверху вместо рамки и заголовок на уровень ниже.
  const Heading = bare ? "h4" : "h3";

  return (
    <section
      className={
        bare
          ? "mt-1 border-t border-[#e5e7eb] pt-5 dark:border-gray-700"
          : "rounded-xl border border-[#e5e7eb] bg-white p-4 shadow-sm md:p-6 dark:border-gray-700 dark:bg-[#1a2632]"
      }
    >
      <div className="flex items-center justify-between gap-2">
        <Heading
          className={`font-bold text-neutral-text dark:text-white ${bare ? "text-sm" : "text-base"}`}
        >
          {title}
        </Heading>
        <span className="rounded-full bg-primary/10 px-2.5 py-1 text-xs font-bold text-primary">
          {liveCount} / {MAX_PHOTOS}
        </span>
      </div>
      <p className="mt-1 mb-3 text-xs leading-relaxed text-[#6b7280]">
        {coverHint} Удерживайте плитку, чтобы переставить.
      </p>

      {/* Область перетаскивания — только на широком экране: на телефоне файлы
          перетаскивать неоткуда, и её место занимает плитка «Добавить». */}
      <div
        className={`group relative mb-3.5 hidden cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-[1.5px] border-dashed px-6 py-5 transition-all duration-base md:flex ${
          dragOver
            ? "border-primary bg-primary/10"
            : "border-[#d1d5db] bg-[#fafbfc] dark:border-gray-600 dark:bg-gray-800/50"
        }`}
        onDragEnter={(event) => {
          event.preventDefault();
          setDragOver(true);
        }}
        onDragOver={(event) => {
          event.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={(event) => {
          event.preventDefault();
          setDragOver(false);
        }}
        onDrop={(event) => {
          event.preventDefault();
          setDragOver(false);
          void addFiles(event.dataTransfer.files);
        }}
      >
        <input
          type="file"
          multiple
          accept="image/jpeg,image/png,image/webp"
          title="Выберите или перетащите фото"
          onChange={(event) => {
            void addFiles(event.target.files);
            // Сброс значения: иначе повторный выбор того же файла не даёт
            // события change, и фото «не добавляется» без всякой ошибки.
            event.target.value = "";
          }}
          className="absolute inset-0 z-10 h-full w-full cursor-pointer opacity-0"
        />
        <div className="flex size-10 items-center justify-center rounded-full border border-[#e5e7eb] bg-white text-gray-400 transition-colors group-hover:text-primary dark:border-gray-600 dark:bg-gray-700">
          <span className="material-symbols-outlined text-xl">cloud_upload</span>
        </div>
        <div className="pointer-events-none text-center">
          <p className="text-[13px] font-bold text-neutral-text dark:text-white">
            Перетащите файлы сюда
          </p>
          <p className="mt-0.5 text-[11px] text-[#6b7280]">
            JPEG, PNG, WebP · до {MAX_FILE_MB} МБ
          </p>
        </div>
      </div>

      <div
        className="grid grid-cols-3 gap-2 md:grid-cols-2 md:gap-2.5"
        style={dragging ? { touchAction: "none", userSelect: "none" } : undefined}
      >
        {photos.map((photo, index) => {
          const isPrimary = index === coverIndex;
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
              className={`group relative aspect-square touch-none overflow-hidden rounded-[10px] border-2 select-none ${
                lifted
                  ? "cursor-grabbing border-primary shadow-[0_12px_28px_rgba(17,20,24,.22)]"
                  : isTarget
                    ? "cursor-grab border-primary ring-2 ring-primary"
                    : isPrimary
                      ? "cursor-grab border-primary/40"
                      : photo.deleted
                        ? "border-dashed border-[#d1d5db] dark:border-gray-600"
                        : "cursor-grab border-[#e5e7eb] dark:border-gray-700"
              }`}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={photo.url}
                alt=""
                draggable={false}
                className={`pointer-events-none h-full w-full object-cover ${
                  photo.deleted ? DELETED_IMAGE_CLASS : ""
                }`}
              />

              {photo.deleted ? <DeletedTileOverlay onRestore={() => restore(index)} /> : null}

              {isPrimary ? (
                <div className="pointer-events-none absolute bottom-1.5 left-1.5 rounded bg-primary px-1.5 py-0.5 text-[9px] font-bold tracking-wider text-white">
                  ОБЛОЖКА
                </div>
              ) : null}
              {photo.file && !photo.deleted ? (
                <div className="pointer-events-none absolute top-1.5 left-1.5 rounded bg-black/70 px-1.5 py-0.5 text-[9px] font-bold tracking-wider text-amber-300">
                  НОВОЕ
                </div>
              ) : null}

              {photo.uploading && !photo.deleted ? (
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-1 bg-black/45 text-white">
                  <Icon name="progress_activity" className="animate-spin text-[24px]" />
                  <span className="text-[11px] font-semibold">Загрузка…</span>
                </div>
              ) : null}

              {photo.uploadError && onUpload && !photo.deleted ? (
                <div
                  title={photo.uploadError}
                  className="absolute inset-x-0 bottom-0 z-10 flex flex-col items-center gap-1 bg-red-600/90 px-1.5 py-1.5 text-center text-white"
                >
                  <span className="flex items-center gap-1 text-[11px] font-semibold">
                    <Icon name="warning" className="text-sm" />
                    Не загрузилось
                  </span>
                  <button
                    type="button"
                    onClick={() => void uploadOne(photo.file as File, onUpload)}
                    className="flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold text-red-700 transition-colors hover:bg-red-50"
                  >
                    <Icon name="refresh" className="text-sm" />
                    Повторить
                  </button>
                </div>
              ) : null}

              {/* На телефоне наведения нет, поэтому крестик стоит на плитке
                  всегда. На широком экране на его месте наведение с двумя
                  кнопками: там ещё и «сделать обложкой», которого пальцу не
                  нужно — обложку он назначает переносом. */}
              <button
                type="button"
                aria-label="Удалить фото"
                onClick={() => remove(index)}
                className={`absolute top-1 right-1 size-8 items-center justify-center rounded-full bg-black/60 text-white transition-colors hover:bg-red-600 md:hidden ${
                  photo.deleted ? "hidden" : "flex"
                }`}
              >
                <span className="material-symbols-outlined text-[18px]">close</span>
              </button>

              <div
                className={`absolute inset-0 hidden items-center justify-center gap-2 bg-black/40 opacity-0 transition-opacity group-hover:opacity-100 ${
                  photo.deleted ? "" : "md:flex"
                }`}
              >
                {!isPrimary ? (
                  <button
                    type="button"
                    title="Сделать обложкой"
                    aria-label="Сделать обложкой"
                    onClick={() => makeCover(index)}
                    className="flex size-8 items-center justify-center rounded-full bg-white text-gray-800 hover:bg-gray-200"
                  >
                    <span className="material-symbols-outlined text-base">star</span>
                  </button>
                ) : null}
                <button
                  type="button"
                  title="Удалить"
                  aria-label="Удалить фото"
                  onClick={() => remove(index)}
                  className="flex size-8 items-center justify-center rounded-full bg-red-500 text-white hover:bg-red-600"
                >
                  <span className="material-symbols-outlined text-base">delete</span>
                </button>
              </div>
            </div>
          );
        })}

        {liveCount < MAX_PHOTOS ? (
          <label className="relative flex aspect-square cursor-pointer flex-col items-center justify-center gap-1 rounded-[10px] border-[1.5px] border-dashed border-[#cbd5e1] bg-[#fbfcfd] text-[#94a3b8] transition-colors hover:border-primary hover:text-primary md:hidden dark:border-gray-600 dark:bg-gray-800/30">
            <input
              type="file"
              multiple
              accept="image/jpeg,image/png,image/webp"
              onChange={(event) => {
                void addFiles(event.target.files);
                event.target.value = "";
              }}
              className="absolute inset-0 cursor-pointer opacity-0"
            />
            <span className="material-symbols-outlined text-[22px]">add</span>
            <span className="text-[10px] font-bold">Добавить</span>
          </label>
        ) : null}
      </div>

      <p className="mt-2.5 text-[11px] text-[#6b7280] md:hidden">
        JPEG, PNG, WebP · до {MAX_FILE_MB} МБ · не больше {MAX_PHOTOS} файлов
      </p>
    </section>
  );
}
