"use client";

import { useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import {
  ALLOWED_TYPES,
  confirmUpload,
  FILE_ACCEPT,
  formatSize,
  initUpload,
  MAX_SIZE,
  resolveContentType,
  uploadToS3,
} from "@/lib/videos";
import type { VideosScope } from "@/lib/videos-scope";

/**
 * Загрузка ролика — трёхшаговая и мимо api-server (см. VIDEO_POSTS_API.md):
 *
 *   1. `POST /api/video-posts/me/init` → presigned POST в S3
 *   2. `POST <upload_url>` (multipart) → байты уходят прямо в бакет
 *   3. `POST /api/video-posts/me/{id}/confirm` → запись встаёт в очередь
 *
 * **Повторять при обрыве нужно шаг 3, а не всю загрузку.** Файл уже в бакете,
 * и `video_post_id` живёт в `pendingConfirm`, пока подтверждение не прошло;
 * кнопка тогда так и называется — «Повторить подтверждение». Заново гнать
 * гигабайт по мобильной сети за то, что оборвался запрос на сотню байт, нельзя.
 * Запись живёт час, потом её вместе с объектом убирает реапер.
 *
 * **Пока идёт заливка, шторка не закрывается ничем** — ни крестиком, ни
 * Escape, ни нажатием по фону, ни жестом (`dismissible`). Закрытие оборвало бы
 * XHR, а запись повисла бы в `pending_upload` до того же реапера, и человек об
 * этом ниоткуда бы не узнал. Отмена есть, но она называется отменой и стоит
 * рядом с полосой.
 *
 * Состояние формы сбрасывается размонтированием: родитель монтирует шторку с
 * `key`, меняющимся на каждое открытие. В оригинале это была
 * `resetUploadForm()`, которую звали из шести мест, и забытый вызов оставлял
 * прошлый файл в следующей загрузке.
 */

type Stage =
  | { kind: "idle" }
  | { kind: "uploading"; label: string; percent: number }
  | { kind: "error"; message: string };

type Props = {
  /** Подписи кабинета: от чьего имени выйдет ролик и пример названия. */
  scope: VideosScope;
  open: boolean;
  onClose: () => void;
  /** Загрузка дошла до конца: список надо перечитать. */
  onUploaded: () => void;
};

export function UploadSheet({ scope, open, onClose, onUploaded }: Props) {
  const [file, setFile] = useState<{ file: File; contentType: string } | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [stage, setStage] = useState<Stage>({ kind: "idle" });
  const [dragOver, setDragOver] = useState(false);

  const fileInput = useRef<HTMLInputElement>(null);
  const pendingConfirm = useRef<number | null>(null);
  const abort = useRef<(() => void) | null>(null);

  const uploading = stage.kind === "uploading";

  function pickFile(picked: File | null | undefined) {
    if (!picked) return;
    setFileError(null);
    const contentType = resolveContentType(picked);
    if (!contentType) {
      setFile(null);
      setFileError("Неподдерживаемый формат. Разрешены MP4, MOV и MKV.");
      return;
    }
    if (picked.size > MAX_SIZE) {
      setFile(null);
      setFileError(`Файл ${formatSize(picked.size)} — больше допустимого 1 ГБ.`);
      return;
    }
    setFile({ file: picked, contentType });
  }

  async function start() {
    if (uploading) return;

    // Повторная попытка после обрыва: файл уже в бакете, нужен только confirm.
    if (pendingConfirm.current !== null) {
      setStage({ kind: "uploading", label: "Подтверждение", percent: 100 });
      try {
        await confirmUpload(pendingConfirm.current);
        pendingConfirm.current = null;
        onUploaded();
      } catch (error) {
        setStage({ kind: "error", message: messageOf(error) });
      }
      return;
    }

    if (!file) return;
    setStage({ kind: "uploading", label: "Подготовка", percent: 0 });
    try {
      const init = await initUpload({
        contentType: file.contentType,
        title: title.trim() || null,
        description: description.trim() || null,
      });
      pendingConfirm.current = init.video_post_id;

      const transfer = uploadToS3(
        init.upload_url,
        init.upload_fields,
        file.file,
        (percent) => setStage({ kind: "uploading", label: "Загрузка файла", percent }),
      );
      abort.current = transfer.abort;
      await transfer.done;
      abort.current = null;

      setStage({ kind: "uploading", label: "Подтверждение", percent: 100 });
      await confirmUpload(init.video_post_id);
      pendingConfirm.current = null;
      onUploaded();
    } catch (error) {
      abort.current = null;
      setStage({ kind: "error", message: messageOf(error) });
    }
  }

  function cancel() {
    if (uploading) {
      abort.current?.();
      abort.current = null;
      setStage({ kind: "idle" });
      return;
    }
    onClose();
  }

  const canSubmit = pendingConfirm.current !== null || (!!file && !uploading);
  const submitLabel =
    pendingConfirm.current !== null ? "Повторить подтверждение" : "Загрузить";

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      dismissible={!uploading}
      title="Загрузка ролика"
      // Форматы и размер здесь не повторяем: их слово в слово говорит подсказка
      // в области выбора файла прямо под шапкой. На это место просится вопрос,
      // на который иначе не отвечает никто, — от чьего имени ролик увидят.
      subtitle={scope.uploadSubtitle}
      footer={
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={cancel}
            className="inline-flex h-12 flex-1 items-center justify-center rounded-xl border border-gray-200 px-4 text-[15px] font-bold text-neutral-text-secondary transition-colors hover:bg-gray-50 md:h-10 md:flex-none md:text-sm"
          >
            {uploading ? "Отменить загрузку" : "Отмена"}
          </button>
          <button
            type="button"
            onClick={start}
            disabled={!canSubmit}
            className="inline-flex h-12 flex-1 items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:pointer-events-none disabled:opacity-50 md:ml-auto md:h-10 md:flex-none md:text-sm"
          >
            <span className="material-symbols-outlined text-xl">cloud_upload</span>
            {submitLabel}
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-4">
        <div
          onClick={() => (uploading ? undefined : fileInput.current?.click())}
          onDragOver={(event) => {
            event.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragOver(false);
            if (!uploading) pickFile(event.dataTransfer.files?.[0]);
          }}
          className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-4 py-7 text-center transition-colors ${
            dragOver
              ? "border-primary bg-primary/5"
              : "border-gray-200 bg-[#fafbfc] hover:border-primary"
          } ${uploading ? "pointer-events-none opacity-60" : ""}`}
        >
          <span className="material-symbols-outlined text-3xl text-neutral-text-secondary">
            video_file
          </span>
          <p className="mt-2 text-sm font-semibold text-neutral-text">
            {file ? file.file.name : "Выберите файл или перетащите сюда"}
          </p>
          <p className="mt-1 text-xs text-neutral-text-secondary">
            {file
              ? `${ALLOWED_TYPES[file.contentType]} · ${formatSize(file.file.size)}`
              : "MP4, MOV или MKV, до 1 ГБ"}
          </p>
          <input
            ref={fileInput}
            type="file"
            accept={FILE_ACCEPT}
            className="hidden"
            onChange={(event) => pickFile(event.target.files?.[0])}
          />
        </div>

        {fileError ? (
          <p role="alert" className="text-sm font-medium text-red-600">
            {fileError}
          </p>
        ) : null}

        <label className="flex flex-col gap-2">
          <span className="text-sm font-semibold text-neutral-text">Заголовок</span>
          <input
            type="text"
            maxLength={200}
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder={scope.titlePlaceholder}
            className="h-12 w-full rounded-xl border border-gray-200 bg-white px-4 text-sm text-neutral-text outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/20"
          />
        </label>

        <label className="flex flex-col gap-2">
          <span className="text-sm font-semibold text-neutral-text">Описание</span>
          <textarea
            rows={3}
            maxLength={2000}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="Необязательно"
            className="w-full resize-y rounded-xl border border-gray-200 bg-white px-4 py-3 text-sm leading-5 text-neutral-text outline-none transition focus:border-primary focus:ring-2 focus:ring-primary/20"
          />
        </label>

        {stage.kind === "uploading" ? (
          <div>
            <div className="flex items-center justify-between text-xs font-semibold text-neutral-text-secondary">
              <span>{stage.label}</span>
              <span className="tabular-nums">{Math.round(stage.percent)}%</span>
            </div>
            <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-gray-100">
              <div
                className="h-full rounded-full bg-primary transition-[width] duration-base"
                style={{ width: `${stage.percent}%` }}
              />
            </div>
          </div>
        ) : null}

        {stage.kind === "error" ? (
          <p role="alert" className="text-sm font-medium text-red-600">
            {stage.message}
          </p>
        ) : null}

        {/* Модерация — не деталь реализации, а ожидание: без этой строки автор,
            не увидев ролик в приложении сразу после обработки, пойдёт в
            поддержку. */}
        <p className="rounded-xl bg-blue-50/60 px-3.5 py-3 text-[13px] leading-snug text-[#3f5c7a]">
          Сначала ролик обрабатывается, потом его смотрит модератор. В ленте
          приложения он появится после одобрения.
        </p>
      </div>
    </BottomSheet>
  );
}

function messageOf(error: unknown): string {
  return error instanceof Error && error.message
    ? error.message
    : "Не удалось загрузить ролик";
}
