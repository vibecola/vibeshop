"use client";

import { motionMs } from "@/lib/motion";
import type { TourAction } from "@/lib/tours";

/**
 * Подсказка и живой документ: как найти цель и как нажать за человека.
 *
 * Цель ищется по метке `data-tour`, а не по классу или тексту: класс меняет
 * любая правка вёрстки, текст переводит Google Translate, а метка не значит
 * ничего, кроме «на это ссылается подсказка», и удалить её случайно труднее.
 *
 * Меток с одним именем в документе бывает несколько, и это не ошибка:
 * панель аккаунта на столе и шторка аккаунта на телефоне рисуют одну и ту же
 * кнопку «Выйти» (один компонент `AccountPanel`), обе стоят в разметке
 * всегда, и различаются они только тем, какая из них сейчас видна. Поэтому
 * берётся первая ВИДИМАЯ метка, и «видима» здесь считается по тем же
 * признакам, по которым закрытое прячут в этом сервисе: `visibility: hidden`
 * у уехавшего сайдбара, `inert` и `aria-hidden` у закрытой панели и шторки.
 */

export function selectorFor(name: string): string {
  return `[data-tour="${name}"]`;
}

function isShown(el: Element): boolean {
  if (el.getClientRects().length === 0) return false;
  if (el.closest("[inert], [aria-hidden='true']")) return false;
  const style = getComputedStyle(el);
  if (style.visibility === "hidden" || style.display === "none") return false;
  return true;
}

/** Первый видимый элемент с меткой; `null`, если такого нет. */
export function findTarget(name: string): HTMLElement | null {
  const candidates = document.querySelectorAll<HTMLElement>(selectorFor(name));
  for (const el of candidates) if (isShown(el)) return el;
  return null;
}

/** Метка вообще есть в документе, видна она или нет. */
export function isPresent(name: string): boolean {
  return document.querySelector(selectorFor(name)) !== null;
}

/**
 * Escape для того, что открыто: панель аккаунта, шторка, ящик «Ещё». Все они
 * слушают `keydown` на документе, и синтетическое событие до них доходит.
 * Слушатель самой подсказки такие события пропускает (`isTrusted`), иначе
 * закрытие панели закрывало бы и подсказку.
 */
function pressEscape(): void {
  document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
}

/** Выполнить действия шага по порядку. Отсутствующая цель молча пропускается. */
export function runActions(actions: TourAction[] | undefined): void {
  for (const action of actions ?? []) {
    if ("escape" in action) {
      pressEscape();
      continue;
    }
    if (action.unless && findTarget(action.unless)) continue;
    findTarget(action.click)?.click();
  }
}

/**
 * Дождаться, пока цель появится и станет видна. Панели и шторки открываются
 * переходом, и в первый кадр после нажатия цель может ещё стоять в `inert`.
 * Ждём не дольше `--duration-drift`: дольше не открывается ничего.
 */
export function waitForTarget(name: string): Promise<HTMLElement | null> {
  return new Promise((resolve) => {
    const deadline = performance.now() + motionMs("drift") * 2;
    const tick = () => {
      const found = findTarget(name);
      if (found) return resolve(found);
      if (performance.now() > deadline) return resolve(null);
      requestAnimationFrame(tick);
    };
    tick();
  });
}

/** Прямоугольник цели в координатах окна, округлённый до пикселя. */
export type Box = { top: number; left: number; width: number; height: number };

export function boxOf(el: Element): Box {
  const rect = el.getBoundingClientRect();
  return {
    top: Math.round(rect.top),
    left: Math.round(rect.left),
    width: Math.round(rect.width),
    height: Math.round(rect.height),
  };
}

export function sameBox(a: Box | null, b: Box | null): boolean {
  if (!a || !b) return a === b;
  return a.top === b.top && a.left === b.left && a.width === b.width && a.height === b.height;
}

/** Скругление цели: вырез повторяет его, чтобы не резать углы кнопки. */
export function radiusOf(el: Element): number {
  const raw = getComputedStyle(el).borderTopLeftRadius;
  const px = parseFloat(raw);
  return Number.isFinite(px) ? Math.min(px, 24) : 8;
}
