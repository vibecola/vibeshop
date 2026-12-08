"use client";

import { Icon } from "@/components/icons/Icon";

/**
 * Откуда у товара категория — только у товаров из выгрузки.
 *
 * Без этой строки человек, переложивший товар руками, не знает, что следующий
 * импорт его не вернёт, а товар из папки не знает, что его можно закрепить.
 */
export function CategorySourceNote({
  source,
  hasCategory,
  busy,
  onFollowFolder,
}: {
  source: "import" | "manual";
  /** Стоит ли категория сейчас: у папки, ждущей категории, её нет. */
  hasCategory: boolean;
  busy: boolean;
  onFollowFolder: () => void;
}) {
  if (source === "import") {
    return (
      <p className="-mt-3 flex items-start gap-1.5 text-[13px] leading-relaxed text-neutral-text-secondary">
        <Icon name="sync" className="mt-0.5 shrink-0 text-base" />
        {hasCategory
          ? "Категория приходит из папки выгрузки. Выберите другую, и импорт её больше не изменит."
          : "Папка выгрузки этого товара ещё ждёт категории. Выберите категорию здесь, и импорт её больше не изменит."}
      </p>
    );
  }
  return (
    <div className="-mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] leading-relaxed text-neutral-text-secondary">
      <Icon name="lock" className="shrink-0 text-base" />
      <span>Категорию выбрали вручную. Импорт её не меняет.</span>
      <button
        type="button"
        onClick={onFollowFolder}
        disabled={busy}
        className="font-bold text-primary hover:underline disabled:opacity-40"
      >
        Брать из выгрузки
      </button>
    </div>
  );
}
