"use client";

import { useEffect } from "react";

/**
 * Где сейчас видимая часть экрана, пока открыта клавиатура: для шторки, которая обязана
 * стоять над ней.
 *
 * `useViewportBottom` клавиатуру сознательно не учитывает (сдвиг только вниз): прижимать
 * к ней нижнюю панель и плавающие кнопки нельзя, они улетели бы на середину экрана. Но
 * шторке с полем ввода внизу (чат по заявке) это и нужно: на iPhone клавиатура не сжимает
 * layout viewport, и `fixed bottom` остаётся под ней. Поэтому это отдельный замер, и
 * включается он явно — `BottomSheet followKeyboard`, только пока шторка открыта.
 *
 * История, чтобы не наступить ещё раз:
 *
 * 1. Низ шторки поднимали на «щуп `fixed bottom-0` минус низ видимой области». На iPhone
 *    открытие клавиатуры сдвигает видимую область вверх (`visualViewport.offsetTop`), чтобы
 *    показать поле; после сдвига разница почти нулевая, и поле оставалось под клавиатурой.
 * 2. Клавиатуру меряли «щупом минус высота видимой области». Координаты щупа WebKit отдаёт
 *    не в тех единицах, что `offsetTop`, — снова мимо. С тех пор замер не трогает координаты
 *    элементов вовсе: клавиатура — насколько `visualViewport.height` ниже своей же высоты
 *    без клавиатуры, шторка ставится на видимую область (`offsetTop` от layout viewport,
 *    как и `fixed`).
 * 3. Шторка ставилась верно, но дёргалась: сдвиг видимой области iOS анимирует сама, и
 *    страница за ним не успевает — ни кадром позже, ни в том же обработчике. Поэтому теперь
 *    сдвига просто не бывает: перед фокусом поле само поднимается над будущей клавиатурой
 *    (`primeKeyboard`), и iOS сдвигать нечего. Высота клавиатуры запоминается с прошлого
 *    раза; в первый раз берётся с запасом, и настоящий замер поправляет её на ходу.
 *
 * Переменные на `<html>`:
 *
 * - `--kb-top` — верх видимой области (`offsetTop`);
 * - `--kb-sheet-h` — её высота;
 * - `--kb-inset` — высота клавиатуры (снимает нижний отступ под «домой»).
 *
 * И класс `kb-open`: шторка с клавиатурой прячет второстепенное (ручку, подзаголовок,
 * вкладки), потому что в Safari над клавиатурой ещё и строка адреса, и места остаётся мало.
 *
 * Клавиатуры нет — ни переменных, ни класса, и шторка ведёт себя как всегда. Пинч-зум их
 * снимает: при `scale != 1` высота видимой области про клавиатуру не говорит ничего.
 */

/** Меньше этого — полосы браузера или панель над клавиатурой, а не сама клавиатура. */
const KEYBOARD_MIN_PX = 120;
/** Первая догадка о клавиатуре, доля видимой высоты: с запасом, у iPhone с Safari ~0,45. */
const FIRST_GUESS = 0.47;
/** Сколько ждать клавиатуру после подготовки, прежде чем решить, что её не будет. */
const PRIME_WAIT_MS = 900;

/** Высота клавиатуры с прошлого открытия: на этом устройстве она та же. */
let knownKeyboard = 0;
/** Подготовка открытой сейчас шторки; `null` — шторки с `followKeyboard` нет. */
let primer: (() => void) | null = null;

/**
 * Поднять шторку над клавиатурой до того, как iOS решит, закрыто ли поле. Звать прямо перед
 * `focus()` поля ввода, в обработчике касания. Без шторки `followKeyboard` ничего не делает.
 */
export function primeKeyboard() {
  primer?.();
}

export function useKeyboardInset(active: boolean) {
  useEffect(() => {
    const vv = window.visualViewport;
    if (!active || !vv) return;
    const root = document.documentElement;

    // Высота видимой области без клавиатуры при текущей ширине. Поворот экрана меняет
    // ширину, и старая высота тогда ничего не значит.
    let width = vv.width;
    let full = Math.max(vv.height, root.clientHeight);
    // Подготовка ждёт клавиатуру: пока ждёт, «клавиатуры нет» из замера не принимается.
    let primedUntil = 0;
    let primeTimer: ReturnType<typeof setTimeout> | undefined;

    // Последние записанные значения: одинаковые не пишутся, лишний пересчёт стилей документа
    // на каждом кадре анимации клавиатуры ни к чему.
    let last = "";
    const write = (inset: number, top: number, height: number) => {
      const next = `${inset}|${top}|${height}`;
      if (next === last) return;
      last = next;
      root.style.setProperty("--kb-inset", `${inset}px`);
      root.style.setProperty("--kb-top", `${top}px`);
      root.style.setProperty("--kb-sheet-h", `${height}px`);
      root.classList.add("kb-open");
    };
    const clear = () => {
      last = "";
      root.style.removeProperty("--kb-inset");
      root.style.removeProperty("--kb-top");
      root.style.removeProperty("--kb-sheet-h");
      root.classList.remove("kb-open");
    };

    // Замер прямо в обработчике, без `requestAnimationFrame`: кадр отставания был виден.
    const measure = () => {
      if (vv.scale !== 1) return clear();
      if (Math.abs(vv.width - width) > 1) {
        width = vv.width;
        full = Math.max(vv.height, root.clientHeight);
      }
      full = Math.max(full, vv.height);
      const keyboard = Math.round(full - vv.height);
      if (keyboard < KEYBOARD_MIN_PX) {
        if (Date.now() < primedUntil) return;
        if (last !== "") clear();
        return;
      }
      knownKeyboard = keyboard;
      primedUntil = 0;
      write(keyboard, Math.max(0, Math.round(vv.offsetTop)), Math.round(vv.height));
    };

    primer = () => {
      if (last !== "" || vv.scale !== 1) return;
      const guess = knownKeyboard || Math.round(full * FIRST_GUESS);
      primedUntil = Date.now() + PRIME_WAIT_MS;
      write(guess, 0, Math.max(0, Math.round(full - guess)));
      // Клавиатура так и не открылась (фокус не случился): вернуть шторку как была.
      clearTimeout(primeTimer);
      primeTimer = setTimeout(() => {
        primedUntil = 0;
        measure();
      }, PRIME_WAIT_MS);
    };

    measure();
    vv.addEventListener("resize", measure);
    vv.addEventListener("scroll", measure);
    return () => {
      primer = null;
      clearTimeout(primeTimer);
      vv.removeEventListener("resize", measure);
      vv.removeEventListener("scroll", measure);
      clear();
    };
  }, [active]);
}
