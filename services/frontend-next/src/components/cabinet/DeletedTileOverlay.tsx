"use client";

import { Icon } from "@/components/icons";

/**
 * Накладка на плитку файла, помеченного к удалению (см. `lib/pending-delete`).
 *
 * Сама картинка под ней обесцвечивается классом `DELETED_IMAGE_CLASS` — у
 * каждой формы своя разметка плитки, а накладка и её текст общие, чтобы три
 * редактора кабинета одинаково отвечали на вопрос «что с этим фото».
 */

export const DELETED_IMAGE_CLASS = "grayscale opacity-40";

export function DeletedTileOverlay({ onRestore }: { onRestore: () => void }) {
  return (
    <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-white/30 p-2 dark:bg-black/30">
      <span className="pointer-events-none rounded bg-black/70 px-1.5 py-0.5 text-[10px] font-bold tracking-wider text-white">
        УДАЛЕНО
      </span>
      <button
        type="button"
        onClick={onRestore}
        className="flex items-center gap-1 rounded-full bg-white px-3 py-1.5 text-xs font-bold text-gray-800 shadow-sm ring-1 ring-black/10 transition-colors hover:bg-gray-100"
      >
        <Icon name="undo" className="text-base" />
        Восстановить
      </button>
    </div>
  );
}
