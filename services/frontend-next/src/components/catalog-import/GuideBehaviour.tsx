"use client";

import { useEffect } from "react";

/**
 * Поведение инструкции: подсветка оглавления и лайтбокс у скриншотов.
 *
 * Инлайновым скриптом это было ровно до тех пор, пока каждый переход был полной
 * перезагрузкой. Из RSC-ответа инлайновый скрипт при клиентском переходе не
 * выполняется, поэтому поведение живёт в эффекте — как у документов в
 * `components/legal/LegalBehaviour`, и по той же причине.
 *
 * Сама разметка сюда пропсом не передаётся и остаётся серверной: тысяча строк
 * HTML уехала бы к браузеру дважды, разметкой и ещё раз во flight-пейлоаде.
 * Компонент работает с уже отрисованным DOM, ровно как прежний скрипт.
 */
export function GuideBehaviour() {
  useEffect(() => {
    const content = document.getElementById("guide-content");
    // Прокручивается `<main>` кабинета, а не документ: плавную прокрутку и
    // блокировку под лайтбоксом надо ставить на него. Прежний скрипт про
    // прокрутку это знал, а про блокировку нет — `overflow: hidden` на `body`
    // не делал ничего, и страница ездила под открытым скриншотом.
    const scroller = content?.closest("main") ?? null;
    if (scroller) scroller.style.scrollBehavior = "smooth";

    const links = Array.from(
      document.querySelectorAll<HTMLAnchorElement>(".toc-link"),
    );
    const map = new Map<Element, HTMLAnchorElement>();
    for (const link of links) {
      const id = link.getAttribute("href")?.slice(1);
      const target = id ? document.getElementById(id) : null;
      if (target) map.set(target, link);
    }

    const spy = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          const link = map.get(entry.target);
          if (!link) continue;
          for (const other of links) other.classList.remove("is-active");
          link.classList.add("is-active");
        }
      },
      { rootMargin: "-80px 0px -65% 0px", threshold: 0 },
    );
    for (const target of map.keys()) spy.observe(target);

    return () => {
      spy.disconnect();
      if (scroller) scroller.style.scrollBehavior = "";
    };
  }, []);

  useEffect(() => {
    const box = document.getElementById("guide-lightbox");
    const content = document.getElementById("guide-content");
    const image = box?.querySelector("img");
    if (!box || !content || !image) return;
    const scroller = content.closest("main");

    // Масштаб и сдвиг открытого скриншота. На телефоне это единственный способ
    // прочитать колонку таблицы: картинка снята на широком экране.
    let scale = 1;
    let tx = 0;
    let ty = 0;
    let startScale = 1;
    let startTx = 0;
    let startTy = 0;
    let startDist = 0;
    let startMidX = 0;
    let startMidY = 0;
    let moved = false;
    let lastType = "mouse";
    let lastTap = 0;
    const points = new Map<number, { x: number; y: number }>();
    const MAX = 5;

    const apply = () => {
      image.style.transform = `translate(${tx}px,${ty}px) scale(${scale})`;
    };
    const reset = () => {
      scale = 1;
      tx = 0;
      ty = 0;
      apply();
    };

    const open = (source: HTMLImageElement) => {
      reset();
      image.src = source.currentSrc || source.src;
      image.alt = source.alt || "";
      box.classList.add("is-open");
      box.setAttribute("aria-hidden", "false");
      if (scroller) scroller.style.overflow = "hidden";
    };
    const close = () => {
      box.classList.remove("is-open");
      box.setAttribute("aria-hidden", "true");
      if (scroller) scroller.style.overflow = "";
      image.src = "";
      reset();
    };

    const onContentClick = (event: MouseEvent) => {
      const picture = (event.target as HTMLElement | null)?.closest?.(
        "figure img",
      ) as HTMLImageElement | null;
      if (picture) open(picture);
    };

    const onPointerDown = (event: PointerEvent) => {
      lastType = event.pointerType;
      image.setPointerCapture(event.pointerId);
      points.set(event.pointerId, { x: event.clientX, y: event.clientY });
      moved = false;
      if (points.size === 2) {
        const [a, b] = [...points.values()];
        startDist = Math.hypot(b.x - a.x, b.y - a.y);
        startMidX = (a.x + b.x) / 2;
        startMidY = (a.y + b.y) / 2;
        startScale = scale;
        startTx = tx;
        startTy = ty;
      } else {
        startMidX = event.clientX;
        startMidY = event.clientY;
        startTx = tx;
        startTy = ty;
      }
    };

    const onPointerMove = (event: PointerEvent) => {
      if (!points.has(event.pointerId)) return;
      points.set(event.pointerId, { x: event.clientX, y: event.clientY });
      if (points.size === 2) {
        const [a, b] = [...points.values()];
        const distance = Math.hypot(b.x - a.x, b.y - a.y);
        scale = Math.min(Math.max((startScale * distance) / startDist, 1), MAX);
        const mx = (a.x + b.x) / 2;
        const my = (a.y + b.y) / 2;
        tx = startTx + (mx - startMidX);
        ty = startTy + (my - startMidY);
        moved = true;
        apply();
      } else if (points.size === 1 && scale > 1) {
        tx = startTx + (event.clientX - startMidX);
        ty = startTy + (event.clientY - startMidY);
        moved = true;
        apply();
      }
    };

    const onPointerUp = (event: PointerEvent) => {
      points.delete(event.pointerId);
      if (points.size === 1) {
        const [p] = [...points.values()];
        startMidX = p.x;
        startMidY = p.y;
        startTx = tx;
        startTy = ty;
        return;
      }
      if (points.size > 0) return;
      if (scale <= 1) reset();
      // Двойной тап приближает и сбрасывает: на телефоне это ожидаемый жест, а
      // одиночный тап отдан закрытию.
      if (!moved && event.pointerType === "touch") {
        const now = Date.now();
        if (now - lastTap < 300) {
          if (scale > 1) {
            reset();
          } else {
            scale = 2.5;
            apply();
          }
          lastTap = 0;
        } else {
          lastTap = now;
        }
      }
    };

    const onBoxClick = (event: MouseEvent) => {
      if (event.target === image && lastType === "touch") return;
      if (moved) {
        moved = false;
        return;
      }
      close();
    };

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && box.classList.contains("is-open")) close();
    };

    content.addEventListener("click", onContentClick);
    image.addEventListener("pointerdown", onPointerDown);
    image.addEventListener("pointermove", onPointerMove);
    image.addEventListener("pointerup", onPointerUp);
    image.addEventListener("pointercancel", onPointerUp);
    box.addEventListener("click", onBoxClick);
    document.addEventListener("keydown", onKeyDown);

    return () => {
      content.removeEventListener("click", onContentClick);
      image.removeEventListener("pointerdown", onPointerDown);
      image.removeEventListener("pointermove", onPointerMove);
      image.removeEventListener("pointerup", onPointerUp);
      image.removeEventListener("pointercancel", onPointerUp);
      box.removeEventListener("click", onBoxClick);
      document.removeEventListener("keydown", onKeyDown);
      if (scroller) scroller.style.overflow = "";
    };
  }, []);

  return null;
}
