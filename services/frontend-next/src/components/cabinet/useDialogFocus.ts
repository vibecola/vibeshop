"use client";

import { useEffect, type RefObject } from "react";

/**
 * Фокус у диалога: перенести внутрь на открытии, держать внутри, вернуть на
 * закрытии.
 *
 * Шторка, лайтбокс и плеер не размонтируются закрытыми, а уезжают классом,
 * и без этого хука с клавиатуры они были тремя дырами сразу: Tab с поля
 * формы уходил в невидимую шторку за краем экрана, открытый диалог не
 * получал фокус вовсе (Tab шёл по странице под ним при объявленном
 * `aria-modal`), а после закрытия фокус оставался в никуда — на `<body>`.
 *
 * Что делает:
 * - `inert` на закрытом узле ставит вызывающая сторона (`inert={!open}`),
 *   это одно слово в разметке. Хук занят остальным;
 * - на открытии запоминает, откуда пришли, и переводит фокус на элемент с
 *   `data-autofocus` внутри панели, а если такого нет, на саму панель
 *   (`tabIndex={-1}` у неё обязателен): диктор читает заголовок диалога,
 *   первый Tab идёт на первый элемент управления;
 * - Tab и Shift+Tab ходят по кругу внутри панели;
 * - на закрытии возвращает фокус туда, откуда пришли, если тот элемент ещё
 *   в документе. Иначе фокус останется на `<body>`, и это лучше, чем на
 *   узле, которого нет.
 *
 * Перевод фокуса откладывается на кадр: панель в момент открытия ещё
 * `inert` (атрибут снимается тем же рендером), а фокус на `inert`-узел
 * браузер молча отклоняет.
 */

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"]), [contenteditable="true"]';

function focusable(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (el) => !el.closest("[inert]") && el.offsetParent !== null,
  );
}

export function useDialogFocus(open: boolean, panelRef: RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (!open) return;
    const panel = panelRef.current;
    if (!panel) return;

    const opener = document.activeElement as HTMLElement | null;

    const raf = requestAnimationFrame(() => {
      const preferred = panel.querySelector<HTMLElement>("[data-autofocus]");
      const target = preferred ?? panel;
      // Диалог, у которого фокус уже внутри (клик по полю в шторке), не
      // трогаем: перевод на заголовок отнял бы у человека набранный текст.
      if (panel.contains(document.activeElement)) return;
      target.focus({ preventScroll: true });
    });

    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Tab" || !panel) return;
      const items = focusable(panel);
      if (items.length === 0) {
        event.preventDefault();
        panel.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (event.shiftKey) {
        if (active === first || !panel.contains(active)) {
          event.preventDefault();
          last.focus();
        }
      } else if (active === last || !panel.contains(active)) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", onKeyDown);

    return () => {
      cancelAnimationFrame(raf);
      document.removeEventListener("keydown", onKeyDown);
      if (opener && opener.isConnected && opener !== document.body) {
        opener.focus({ preventScroll: true });
      }
    };
  }, [open, panelRef]);
}
