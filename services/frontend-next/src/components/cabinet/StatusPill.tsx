"use client";

import { Icon, type IconName } from "@/components/icons";

/**
 * Плашка состояния публикации: опубликовано, черновик, не виден людям.
 *
 * Одна на работы, статьи и редактор работы. До неё каждый раздел говорил про
 * то же самое по-своему: капсом в шапке редактора, строчными у статей, со
 * значком у роликов, точкой у профиля. Слова и цвета здесь одни, чтобы
 * «черновик» выглядел одинаково, где бы ни встретился.
 *
 * Две формы: `overlay` — на обложке плитки, залитая цветом с белым текстом;
 * обычная — в строке, бледная заливка и цветной текст.
 */
export type PublishState = "published" | "draft" | "hidden";

const LABEL: Record<PublishState, string> = {
  published: "Опубликовано",
  draft: "Черновик",
  hidden: "Не виден людям",
};

const ICON: Record<PublishState, IconName> = {
  published: "visibility",
  draft: "draft",
  hidden: "visibility_off",
};

const INLINE: Record<PublishState, string> = {
  published: "bg-primary/10 text-primary",
  draft: "bg-[#f0f2f4] text-neutral-text-secondary",
  hidden: "bg-amber-100 text-amber-700",
};

const OVERLAY: Record<PublishState, string> = {
  published: "bg-primary text-white",
  draft: "bg-gray-500 text-white",
  hidden: "bg-amber-500 text-white",
};

export function StatusPill({
  state,
  overlay = false,
  label,
  className = "",
}: {
  state: PublishState;
  overlay?: boolean;
  /** Своё слово вместо общего: «Опубликована» у работы женского рода. */
  label?: string;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex max-w-full items-center gap-1 text-[11px] font-bold ${
        overlay
          ? `rounded-md py-0.5 pl-1.5 pr-2 leading-[15px] ${OVERLAY[state]}`
          : `h-5 rounded-full px-2 ${INLINE[state]}`
      } ${className}`}
    >
      <Icon name={ICON[state]} className="shrink-0 text-[13px]" />
      <span className="truncate">{label ?? LABEL[state]}</span>
    </span>
  );
}
