"use client";

import { useEffect } from "react";

/**
 * Выводит значки Material Symbols из машинного перевода страницы.
 *
 * Значок — это лигатура: в разметке лежит слово `arrow_back`, а шрифт рисует
 * вместо него стрелку. Гугл-переводчик видит обычный текст и переводит его —
 * лигатура рассыпается, и вместо иконок на экране появляются слова.
 * translate="no" выводит поддерево из перевода, класс notranslate делает то же
 * для встраиваемого виджета translate.google.com (он на атрибут не смотрит).
 *
 * Порт того же механизма из services/frontend/static/js/utils.js. Наблюдатель,
 * а не атрибут в JSX, по той же причине: иконки рисуются в десятке компонентов
 * и часть — по данным с сервера, так что проставлять атрибут пришлось бы
 * помнить в каждом новом месте.
 */

// Только шрифтовые значки. Инлайновый SVG (`components/icons/Icon`) носит тот
// же класс ради старых CSS-правил, но текста в нём нет, и переводить нечего.
// Помечать его вредно: наблюдатель успевает дописать класс в серверную разметку
// ещё не гидратированной границы `Suspense`, и React видит расхождение
// атрибутов (так было на /admin/activity).
const ICON_SELECTOR = ".material-symbols-outlined:not(svg):not([translate])";

function markIcon(element: Element) {
  element.setAttribute("translate", "no");
  element.classList.add("notranslate");
}

function markIcons(root: Node) {
  if (!(root instanceof Element)) return;
  if (root.matches(ICON_SELECTOR)) markIcon(root);
  root.querySelectorAll(ICON_SELECTOR).forEach(markIcon);
}

export function NoTranslateIcons() {
  useEffect(() => {
    markIcons(document.body);

    // React перерисовывает списки на каждой смене периода и вкладки, а иконки
    // внутри создаются заново — разовый проход по загрузке пометил бы только
    // первый кадр.
    const observer = new MutationObserver((records) => {
      records.forEach((record) => record.addedNodes.forEach(markIcons));
    });
    observer.observe(document.body, { childList: true, subtree: true });

    return () => observer.disconnect();
  }, []);

  return null;
}
