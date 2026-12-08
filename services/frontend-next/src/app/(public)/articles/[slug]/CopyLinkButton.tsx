"use client";

import { useEffect, useRef, useState } from "react";

import { Icon } from "@/components/icons";

/**
 * «Скопировать ссылку» под заголовком статьи.
 *
 * Системное меню «Поделиться» здесь не зовётся: на десктопных Firefox и Chrome
 * его нет вовсе, и `npm run test:compat` запрещает его по этой причине. Ссылку
 * копируют, а вставляют уже куда нужно.
 *
 * Что копировать, решает страница (сейчас это короткая ссылка `/a/`), а не
 * строка браузера: в той бывают метки рекламы и якорь раздела, и расшаренная
 * ссылка несла бы их дальше.
 */
export function CopyLinkButton({ url }: { url: string }) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setState("done");
    } catch {
      // Вне https и без жеста буфер отказывает: говорим об этом словами, а не
      // молчанием, иначе нажатие выглядит как промах.
      setState("failed");
    }
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setState("idle"), 2500);
  }

  const done = state === "done";
  return (
    <button
      type="button"
      onClick={copy}
      className="inline-flex min-h-11 items-center gap-1.5 font-bold text-primary transition-colors duration-fast ease-out hover:text-primary-dark"
    >
      <Icon name={done ? "check" : "link"} className="text-lg" />
      <span aria-live="polite">
        {done
          ? "Ссылка скопирована"
          : state === "failed"
            ? "Не удалось скопировать"
            : "Скопировать ссылку"}
      </span>
    </button>
  );
}
