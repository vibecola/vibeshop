"use client";

import type { KeyboardEvent } from "react";

/**
 * Клавиатура у ряда вкладок: стрелки ходят по соседям, Home и End — по краям.
 *
 * Полосы `role="tablist"` в кабинете и админке объявлены вкладками, но без
 * этого обработчика ими были только для диктора: с клавиатуры каждая вкладка
 * оставалась просто кнопкой, и Tab шёл по всему ряду. Здесь то, чего ждёт
 * человек от вкладок: стрелка переводит фокус на соседнюю и нажимает её.
 * Один обработчик на все ряды, а не своя копия в каждом: рядов десять.
 *
 * Нажатие, а не только фокус: у этих рядов выбор и есть переход, и второй
 * Enter после стрелки был бы лишним. Отключённые и спрятанные вкладки
 * пропускаются.
 */
export function tablistKeyDown(event: KeyboardEvent<HTMLElement>) {
  const keys = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"];
  if (!keys.includes(event.key)) return;
  const tabs = Array.from(
    event.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]'),
  ).filter((tab) => !tab.hasAttribute("disabled") && tab.offsetParent !== null);
  if (tabs.length < 2) return;
  const current = tabs.findIndex((tab) => tab === document.activeElement || tab.contains(document.activeElement));
  if (current === -1) return;
  event.preventDefault();
  let next = current;
  if (event.key === "Home") next = 0;
  else if (event.key === "End") next = tabs.length - 1;
  else if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
    next = (current - 1 + tabs.length) % tabs.length;
  } else next = (current + 1) % tabs.length;
  tabs[next].focus();
  tabs[next].click();
}
