"use client";

import { useEffect, useState } from "react";

import { useToast } from "@/components/ui/Toast";

/**
 * Кнопка «скопировать» с отметкой об успехе.
 *
 * Заведена потому, что этот кусок уже написан в кабинете трижды —
 * партнёрская ссылка и ссылка на смену пароля в `admin/AccountSection.tsx`,
 * ссылка на статью в `expert/articles` — и каждый раз с одной и той же парой
 * `copied` + таймер на две секунды. Четвёртая копия на экране инвайт-кодов
 * (там их сразу три: код, ссылка и «скопировать все») разошлась бы с
 * остальными на первой же правке текста ошибки.
 *
 * `navigator.clipboard` отсутствует на http без localhost и в старых webview,
 * и там же он бросает без всякого объяснения. Поэтому неудача обязана быть
 * словами: рядом всегда лежит сам текст, и его можно выделить руками.
 *
 * Две формы одной кнопки: `label` даёт обычную кнопку с подписью, без него —
 * значок в строке таблицы. Разные компоненты для этого не нужны: вопрос один,
 * и различается только то, есть ли рядом место под слово.
 *
 * `className` дописывается к своим классам, а не заменяет их, поэтому цвета и
 * рамку задавать им можно, а размеры и отступы — нет: у Tailwind порядок в
 * атрибуте ничего не решает, и `px-2` рядом с `px-3` выиграет не тот, что
 * написан позже.
 */

type Props = {
  /** Что кладём в буфер. */
  value: string;
  /** Подпись. Без неё кнопка рисуется одним значком. */
  label?: string;
  /** Подпись после успеха. По умолчанию «Скопировано». */
  copiedLabel?: string;
  /** Что сказать в тосте после успеха. Без него тоста нет: хватает самой отметки. */
  toastMessage?: string;
  title?: string;
  className?: string;
};

export function CopyButton({
  value,
  label,
  copiedLabel = "Скопировано",
  toastMessage,
  title,
  className = "",
}: Props) {
  const toast = useToast();
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(timer);
  }, [copied]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      if (toastMessage) toast(toastMessage);
    } catch {
      toast("Не удалось скопировать. Выделите текст и скопируйте вручную.", "error");
    }
  }

  // 40px в обеих формах: кнопку нажимают пальцем в строке списка, и 32px
  // значок промахивался на соседнее «Удалить».
  const base = label
    ? "inline-flex h-10 items-center justify-center gap-1.5 rounded-lg px-3 text-sm font-bold transition-colors"
    : "inline-flex size-10 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors hover:bg-gray-100 hover:text-neutral-text";

  return (
    <button
      type="button"
      onClick={() => void copy()}
      title={title ?? label ?? "Скопировать"}
      className={`${base} ${className}`}
    >
      <span className="material-symbols-outlined text-[18px]">
        {copied ? "check" : "content_copy"}
      </span>
      {label ? <span>{copied ? copiedLabel : label}</span> : null}
    </button>
  );
}
