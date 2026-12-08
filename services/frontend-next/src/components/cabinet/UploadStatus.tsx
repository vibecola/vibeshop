"use client";

import { Icon } from "@/components/icons";

/**
 * Что видно, пока выбранная картинка едет на сервер (`usePendingUpload`), и
 * если не доехала. Одно место на логотип компании и портрет специалиста, в
 * профиле и в мастере настройки.
 *
 * Спиннер лежит поверх превью и не ловит нажатия: превью — это кнопка выбора
 * файла, и выбрать другой можно и во время загрузки. «Повторить» стоит рядом с
 * превью, а не на нём: кнопка внутри кнопки — недопустимая разметка, и нажатие
 * досталось бы обеим.
 */

/** Затемнение со спиннером поверх превью. Форму скругления берёт у родителя. */
export function UploadSpinner({ active }: { active: boolean }) {
  if (!active) return null;
  return (
    <span className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-1 bg-black/45 text-white">
      <Icon name="progress_activity" className="animate-spin text-[26px]" />
      <span className="sr-only">Загрузка…</span>
    </span>
  );
}

/** Строка ошибки с «Повторить». `error` — то, что ответил сервер. */
export function UploadFailed({
  error,
  onRetry,
  align = "responsive",
}: {
  error: string | null;
  onRetry: () => void;
  /** `responsive` — слева на телефоне, по центру выше md (как подпись под превью профиля). */
  align?: "responsive" | "start" | "center";
}) {
  if (!error) return null;
  return (
    <div
      role="alert"
      className={`mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs leading-snug text-red-600 ${
        align === "center"
          ? "justify-center text-center"
          : align === "responsive"
            ? "md:justify-center md:text-center"
            : ""
      }`}
    >
      <span className="flex items-center gap-1">
        <Icon name="warning" className="shrink-0 text-sm" />
        Не загрузилось. {error}
      </span>
      <button
        type="button"
        onClick={onRetry}
        className="flex h-9 items-center gap-1 font-bold text-red-700 underline md:h-auto md:hover:text-red-800"
      >
        <Icon name="refresh" className="text-sm" />
        Повторить
      </button>
    </div>
  );
}
