"use client";

import { useEffect, useRef, type RefObject } from "react";

/**
 * Поле ввода ростом с текст: рамка тянется вниз, пока человек печатает.
 *
 * Описание проекта и карточки товара («О товаре», «Комплектация», «Гарантия»)
 * заполняют абзацами, а не строкой. В поле фиксированной высоты видно три
 * строки из пятнадцати: чтобы перечитать написанное, приходится прокручивать
 * поле внутри прокручиваемой страницы, и на телефоне палец почти всегда
 * промахивается — уезжает страница, а не текст. Растущее поле показывает
 * написанное целиком, а прокрутка остаётся одна на экран.
 *
 * Хук общий, а не по копии на редактор: полей уже шесть на двух экранах, плюс
 * поле ответа в поддержке, и разойтись им негде — измерение высоты везде одно.
 *
 * Замер: `auto` перед снятием `scrollHeight` обязателен — иначе он помнит
 * прежнюю высоту, и поле умеет только расти. Пол берётся из атрибута `rows`:
 * при `height: auto` `clientHeight` — это и есть высота, которую `rows` дал,
 * так что пустое поле остаётся тем же, чем было, и число из разметки не
 * приходится повторять в коде. Рамка прибавляется отдельно: `box-sizing:
 * border-box` считает её внутри `height`, а `scrollHeight` — нет, и без
 * поправки последняя строка обрезается на пару пикселей.
 */
export function useAutoGrow(
  value: string,
  maxPx?: number,
): RefObject<HTMLTextAreaElement | null> {
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const node = ref.current;
    if (!node) return;

    const grow = () => {
      node.style.height = "auto";
      // Поле в скрытом поддереве не измерить: оба размера нули. Оставляем
      // высоту от `rows` — как только его покажут, эффект пройдёт снова.
      if (!node.clientHeight && !node.scrollHeight) return;
      const border = node.offsetHeight - node.clientHeight;
      const wanted = Math.max(node.scrollHeight, node.clientHeight);
      const height = maxPx ? Math.min(wanted, maxPx) : wanted;
      node.style.height = `${height + border}px`;
      // `scrollHeight` — целое, а строка занимает дробную высоту: на длинном
      // тексте не хватает пикселя, и последняя строка срезается сверху.
      // Второй замер добирает остаток. Упёршемуся в потолок полю он не нужен:
      // там текст обязан прокручиваться внутри.
      if (height === wanted) {
        const left = node.scrollHeight - node.clientHeight;
        if (left > 0) node.style.height = `${node.offsetHeight + left}px`;
      }
    };

    grow();
    // Перенос строк зависит от ширины: поворот телефона, раскрытие сайдбара и
    // перестройка колонок меняют число строк, не тронув сам текст. Следим за
    // шириной самого поля, а не окна: колонка может сузиться и без resize. Своя
    // смена высоты наблюдателя не будит — сравниваем только ширину.
    let width = node.clientWidth;
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => {
            if (node.clientWidth === width) return;
            width = node.clientWidth;
            grow();
          });
    observer?.observe(node);
    window.addEventListener("resize", grow);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", grow);
    };
  }, [value, maxPx]);

  return ref;
}
