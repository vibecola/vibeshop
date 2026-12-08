"use client";

import { useEffect, useRef } from "react";

/**
 * Сдвиг, которым `fixed bottom-0` доводится до настоящего низа видимой области.
 *
 * На iPhone низ экрана не знает ни одна единица CSS, и это выяснилось дважды.
 * `fixed bottom: 0` отмеряется от layout viewport, замеренного при ВИДИМЫХ
 * панелях браузера: стоит прокрутке спрятать адресную строку, и панель
 * зависает на её высоте, а под ней видна полоса фона страницы (замерено по
 * скриншоту — ровно 56px). Прокрутка обратно возвращала строку, щель
 * пропадала, и выглядело это как «панель можно подвинуть вниз руками».
 *
 * Починить это привязкой к `100dvh` нельзя, и попытка стоила регресса:
 * `100dvh` ведёт себя как БОЛЬШОЙ viewport и обратно не сжимается. При видимых
 * панелях браузера корень кабинета оказывается выше видимой области — документ
 * становится прокручиваемым, и уезжает вся страница вместе с навигацией.
 * То есть две единицы промахиваются в разные стороны: `fixed` меряет малый
 * viewport, `dvh` большой, а видимый в этот момент — тот или другой. Поэтому
 * корень кабинета теперь `--app-h` (в браузере малый viewport, документу нечего
 * прокручивать), а этот замер остаётся на случай, когда панели браузера
 * сворачиваются всё равно: Chrome на iOS убирает свою нижнюю полосу и от
 * жеста внутри `<main>`.
 *
 * Настоящий низ знает только `visualViewport`. Поэтому здесь не формула, а
 * замер: щуп — пустой блок нулевой высоты на том же `fixed bottom-0`, что и
 * панель, — говорит, где браузер В САМОМ ДЕЛЕ рисует низ `fixed`-слоя, а
 * `offsetTop + height` говорит, где низ видимой области. Разница уходит в
 * `--vv-bottom` на `<html>`, и её забирает `bottom` у панели и у плавающих
 * кнопок. Щуп нужен именно измерением: считать то же самое через
 * `documentElement.clientHeight` значит поверить в свою модель ICB, а она уже
 * один раз оказалась неверной.
 *
 * Сдвиг всегда вниз или никуда. Вверх — это случай клавиатуры: она сжимает
 * `visualViewport` вдвое, и панель улетела бы на середину экрана. Прижать её к
 * клавиатуре — отдельное решение, и принимать его молча, побочным эффектом
 * замера, нельзя.
 *
 * Пинч-зум обнуляет сдвиг: при `scale != 1` координаты щупа и видимой области
 * в разных единицах, и вычитание одного из другого не значит ничего.
 *
 * Два правила ниже — про ВРЕМЯ замера, и оба из-за того, что панели браузера
 * убираются анимацией, а щуп и `visualViewport` во время неё рассинхронизованы:
 * `height` уже новая, положение `fixed`-слоя ещё старое. Замер в этот момент
 * даёт сдвиг больше настоящего, то есть на глазах роняет панель ниже экрана —
 * и возвращает её кадром позже. Поэтому:
 *
 * 1. Сдвиг ВНИЗ применяется только после того, как viewport затих
 *    (`SETTLE_MS`), и меряется заново в этот момент — по неподвижной картинке.
 * 2. Сдвиг ВВЕРХ (панель возвращается ближе к содержимому) применяется сразу:
 *    ошибиться тут можно только в безопасную сторону, а ждать — значит на
 *    время оставить панель за нижним краем.
 *
 * И ещё одно — про ВЕЛИЧИНУ. Сдвиг ограничен четвертью видимой высоты: полоса
 * браузера столько не занимает никогда, а всё, что больше, — это промах
 * замера, и стоит он ушедшей с экрана навигации.
 *
 * В установленном приложении `visualViewport` про низ врёт тоже, но врёт не
 * всегда, и это вторая половина той же истории. Окно там короче экрана ровно
 * на верхнюю зону (793 против 852 на iPhone с Dynamic Island), а вот стоит
 * оно по-разному. Со строкой состояния поверх страницы окно идёт от верха
 * экрана, и `fixed bottom-0` кончается на 59pt выше нижнего края — поправка
 * нужна. Когда окно вставлено ПОД строку состояния, оно кончается ровно на
 * низу экрана, и поправка не нужна вовсе. Обе геометрии бывают у одного и
 * того же приложения (почему — у `--app-h` в globals.css), а отличает их
 * `env(safe-area-inset-top)`: 59 в первой, 0 во второй.
 *
 * Поэтому низ в standalone берётся из окна плюс эта зона — щуп ниже, та же
 * формула, что у `--app-h`. `100lvh` тут стоял раньше и годился только для
 * первой геометрии: экран целиком он отдаёт в обеих, и во второй ронял весь
 * `fixed`-слой на 59pt ниже экрана — панель уезжала за нижний край, на виду
 * оставалась одна её кромка. В браузере так нельзя и подавно: там `lvh` —
 * высота со спрятанными панелями, а не то, что видно сейчас.
 */

/** Сколько миллисекунд viewport должен молчать, чтобы замеру можно было верить. */
const SETTLE_MS = 160;

export function useViewportBottom() {
  const probeRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const vv = window.visualViewport;
    const probe = probeRef.current;
    if (!vv || !probe) return;

    let raf = 0;
    let settle: ReturnType<typeof setTimeout> | undefined;
    let applied = 0;

    // Щуп низа экрана для установленного приложения (см. заголовок): окно
    // плюс верхняя зона. Зона нулевая — значит окно и так кончается на низу
    // экрана, и щуп возвращает то же, что `visualViewport`, то есть поправку
    // в ноль. Формула повторяет `--app-h` из globals.css намеренно.
    const screenProbe = document.createElement("div");
    screenProbe.style.cssText =
      "position:fixed;top:0;left:0;width:0;height:calc(100svh + env(safe-area-inset-top, 0px));visibility:hidden;pointer-events:none";
    document.body.appendChild(screenProbe);

    const measure = () => {
      if (vv.scale !== 1) return 0;
      const visible = vv.offsetTop + vv.height;
      const bottom = document.documentElement.classList.contains("pwa-standalone")
        ? Math.max(visible, screenProbe.offsetHeight)
        : visible;
      const gap = bottom - probe.getBoundingClientRect().bottom;
      const limit = vv.height / 4;
      return Math.max(0, Math.min(Math.round(gap), Math.round(limit)));
    };

    const write = (shift: number) => {
      applied = shift;
      document.documentElement.style.setProperty("--vv-bottom", `${-shift}px`);
    };

    const check = () => {
      raf = 0;
      const shift = measure();
      // Вверх — сразу, вниз — только с затихшего viewport (см. заголовок).
      if (shift <= applied) write(shift);
    };

    // Панели браузера убираются анимацией, и `resize` за неё приходит не один
    // раз. Кадр между замерами склеивает эту очередь в один пересчёт, а таймер
    // ждёт конца всей очереди и меряет уже по неподвижной картинке.
    const schedule = () => {
      if (!raf) raf = requestAnimationFrame(check);
      if (settle) clearTimeout(settle);
      settle = setTimeout(() => {
        settle = undefined;
        write(measure());
      }, SETTLE_MS);
    };

    write(measure());
    vv.addEventListener("resize", schedule);
    vv.addEventListener("scroll", schedule);
    window.addEventListener("orientationchange", schedule);

    return () => {
      if (raf) cancelAnimationFrame(raf);
      if (settle) clearTimeout(settle);
      vv.removeEventListener("resize", schedule);
      vv.removeEventListener("scroll", schedule);
      window.removeEventListener("orientationchange", schedule);
      screenProbe.remove();
      document.documentElement.style.removeProperty("--vv-bottom");
    };
  }, []);

  return probeRef;
}
