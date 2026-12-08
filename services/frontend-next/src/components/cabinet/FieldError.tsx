"use client";

import { Icon } from "@/components/icons";

/**
 * Ошибка под полем: красная строка со значком, объявленная диктору.
 *
 * Одна рамка на онбординги и редакторы. Раньше редактор товара, редактор
 * работы и анкета специалиста ругались тостом: «Введите название» четыре
 * секунды висело в углу и гасло, а поле с ошибкой оставалось таким же, как
 * соседние, и на длинной форме телефона его приходилось искать. Онбординг
 * компании при этом уже умел иначе, и эта строка — его `FieldError`, вынесенный
 * для всех.
 *
 * Цвет не стоит один: значок рядом читается и дальтоником.
 */
export function FieldError({ id, children }: { id?: string; children: React.ReactNode }) {
  return (
    <p id={id} role="alert" className="mt-1.5 flex items-start gap-1.5 text-[13px] font-medium text-red-500">
      <Icon name="error" className="mt-px shrink-0 text-base" />
      <span>{children}</span>
    </p>
  );
}

/**
 * Привести человека к полю с ошибкой: прокрутить и поставить фокус.
 *
 * `scrollIntoView` с центром, а не «в начало»: под липкой шапкой редактора
 * поле, прокрученное к самому верху, оказалось бы под ней. Фокус ставится
 * после прокрутки без своей прокрутки, иначе они спорили бы за положение.
 * Пустой id или отсутствующий узел молча ничего не делают: ошибка при этом
 * всё равно стоит под полем, а звать сюда обязан сам редактор.
 */
export function focusField(id: string) {
  const node = document.getElementById(id);
  if (!node) return;
  node.scrollIntoView({ block: "center", behavior: "smooth" });
  if (node instanceof HTMLElement) node.focus({ preventScroll: true });
}
