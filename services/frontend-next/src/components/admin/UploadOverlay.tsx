"use client";

import { Icon } from "@/components/icons";
import type { UploadStatus } from "@/components/cabinet/usePendingUpload";

/**
 * Слой поверх превью картинки, которая уехала на сервер при выборе: крутилка
 * на загрузке, «Не загрузилось» и «Повторить» на ошибке.
 *
 * Картинка категории и снимок комнаты в админке. Саму загрузку держит общий
 * `cabinet/usePendingUpload` (тот же, что у логотипа и портрета): второй хук с
 * той же логикой разошёлся бы с первым на первой же правке. Здесь только вид:
 * в админке превью не кнопка выбора, поэтому «Повторить» помещается прямо на
 * нём, а не строкой рядом, как в `cabinet/UploadStatus`.
 */
export function UploadOverlay({
  status,
  error,
  onRetry,
  compact = false,
}: {
  status: UploadStatus;
  error: string | null;
  onRetry: () => void;
  compact?: boolean;
}) {
  if (status === "uploading") {
    return (
      <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-1.5 bg-black/45 text-white">
        <Icon name="progress_activity" className="animate-spin text-[28px]" />
        {compact ? null : <span className="text-xs font-semibold">Загрузка…</span>}
      </div>
    );
  }
  if (status === "error") {
    return (
      <div
        title={error ?? undefined}
        className="absolute inset-x-0 bottom-0 flex flex-col items-center gap-1.5 bg-red-600/90 px-2 py-2 text-center text-white"
      >
        {compact ? null : (
          <span className="flex items-center gap-1 text-xs font-semibold">
            <Icon name="warning" className="text-sm" />
            Не загрузилось
          </span>
        )}
        <button
          type="button"
          onClick={onRetry}
          className="flex items-center gap-1 rounded-full bg-white px-3 py-1 text-xs font-semibold text-red-700 transition-colors hover:bg-red-50"
        >
          <Icon name="refresh" className="text-sm" />
          Повторить
        </button>
      </div>
    );
  }
  return null;
}
