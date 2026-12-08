"use client";

import { useEffect, useState } from "react";

/**
 * Тронули ли экран прокруткой — сигнал для липких полос кабинета.
 *
 * Прокручивается `<main>` оболочки, а не окно: слушатель на `window` не
 * сработал бы здесь ни разу. Отсюда же и место хука — рядом с `CabinetChrome`,
 * который эту область прокрутки и создаёт: полос, которым нужен этот сигнал,
 * в кабинете уже четыре (аналитика, товары, ролики, профиль), и вторая копия
 * подписки разошлась бы с первой на первой же правке порога.
 *
 * Порог не ноль: касание списка на телефоне сдвигает его на пару пикселей и
 * возвращает обратно, а полоса, мигающая фоном от такого касания, читается
 * как подёргивание страницы.
 */
const STICKY_AFTER = 4;

export function useMainScrolled(): boolean {
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    const main = document.querySelector("main");
    if (!main) return;
    let frame = 0;
    const onScroll = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        setScrolled(main.scrollTop > STICKY_AFTER);
      });
    };
    main.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    return () => {
      main.removeEventListener("scroll", onScroll);
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);

  return scrolled;
}
