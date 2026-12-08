"use client";

import { useEffect, type RefObject } from "react";
import { usePathname } from "next/navigation";

/**
 * Память прокрутки кабинета: вернувшись к списку, человек стоит там, где ушёл.
 *
 * **Почему это вообще пришлось писать.** Прокручивается не окно, а `<main>` с
 * `overflow-y-auto` — окно в кабинете не прокручивается никогда. Всё
 * восстановление прокрутки, которое умеют браузер и роутер Next, работает по
 * окну, то есть здесь не делает ничего: возврат к списку статей всегда приводил
 * на его верх, и до строки, с которой человек ушёл, приходилось листать заново.
 *
 * **Почему по адресу, а не по записи истории.** Назад отсюда возвращаются двумя
 * способами: кнопкой браузера и ссылкой «Все статьи» в шапке карточки. Вторая —
 * обычный переход вперёд, никакого `popstate` в ней нет, и различать их значило
 * бы чинить половину случаев. Ключ — путь, и оба способа попадают в один.
 *
 * Побочный эффект осознанный: пункт меню, ведущий на уже посещённый список,
 * тоже вернёт на прежнее место. Для списка это то же самое «вернуться к
 * работе», а не потеря: хранилище сессионное и умирает вместе со вкладкой.
 *
 * **Почему запись по нажатию, а не по прокрутке.** Это единственный способ,
 * который работает. Роутер меняет содержимое `<main>` до того, как эффекты
 * успевают что-либо сохранить: карточка ниже списка, `scrollHeight` падает, и
 * браузер сам обрезает `scrollTop` до нового предела — до нуля. Сохранение
 * «при уходе» записывало бы именно этот ноль, а событие `scroll` от обрезки
 * приходит неотличимым от настоящей прокрутки. Нажатие же случается ДО смены
 * содержимого, и в этот момент `scrollTop` ещё настоящий.
 *
 * Слушатель висит на документе, а не на `<main>`: уходят и по строке списка, и
 * по пункту меню в сайдбаре, который лежит снаружи.
 *
 * **Почему не просто присвоить `scrollTop` на входе.** Экраны раздела грузят
 * данные из браузера, и первый кадр — скелетон: прокручивать в этот момент
 * некуда, высоты ещё нет. Поэтому попытка повторяется, пока содержимое растёт
 * (`ResizeObserver`), и бросается по одному из трёх поводов: место нашлось,
 * вышел срок, человек начал листать сам. Последнее обязательно: дёрнуть экран
 * под руками через секунду после открытия хуже, чем не восстановить вовсе.
 */

const PREFIX = "cabinet-scroll:";

/**
 * Сколько ждать, пока приедут данные. Двух секунд хватает на обычный ответ;
 * дальше человек уже смотрит на экран, и прыжок под его взглядом читается как
 * сбой, а не как удобство.
 */
const BUDGET_MS = 2000;

/** Клавиши, которыми листают: нажали — значит, дальше человек ведёт сам. */
const SCROLL_KEYS = new Set([
  "ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End", " ",
]);

export function useScrollMemory(ref: RefObject<HTMLElement | null>) {
  const pathname = usePathname();

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    const key = PREFIX + pathname;

    const remember = () => {
      try {
        sessionStorage.setItem(key, String(Math.round(el.scrollTop)));
      } catch {
        // Приватный режим и запрет на хранилище: память прокрутки — удобство,
        // а не работа экрана, и падать из-за неё нечему.
      }
    };

    // Перехват на всплытии наверх, до того как роутер сменит содержимое.
    // Пассивный: ничего не отменяет, только читает положение.
    document.addEventListener("click", remember, { capture: true, passive: true });
    // Полная перезагрузка документа: обычные `<a>`, выход и перезагрузка
    // уходят без клиентского перехода.
    window.addEventListener("pagehide", remember);

    let saved = 0;
    try {
      saved = Number(sessionStorage.getItem(key)) || 0;
    } catch {
      saved = 0;
    }

    let observer: ResizeObserver | null = null;
    let deadline = 0;

    const onKey = (event: KeyboardEvent) => {
      if (SCROLL_KEYS.has(event.key)) stop();
    };
    function stop() {
      observer?.disconnect();
      observer = null;
      if (deadline) {
        clearTimeout(deadline);
        deadline = 0;
      }
      el?.removeEventListener("wheel", stop);
      el?.removeEventListener("touchstart", stop);
      window.removeEventListener("keydown", onKey);
    }

    const attempt = () => {
      // Ждём, пока прокручивать станет куда. Пока приехал скелетон, высоты нет,
      // и присвоение молча дало бы ноль — то есть тот самый верх страницы.
      if (el.scrollHeight - el.clientHeight < saved) return;
      el.scrollTop = saved;
      stop();
    };

    if (saved > 0) {
      el.addEventListener("wheel", stop, { passive: true });
      el.addEventListener("touchstart", stop, { passive: true });
      window.addEventListener("keydown", onKey);
      observer = new ResizeObserver(attempt);
      observer.observe(el);
      for (const child of Array.from(el.children)) observer.observe(child);
      deadline = window.setTimeout(stop, BUDGET_MS);
      attempt();
    } else if (!window.location.hash) {
      // Переход вперёд на непосещённый адрес обязан начинаться с начала.
      // Прокрутку сбрасываем руками: `<main>` тот же самый элемент, роутер его
      // не пересоздаёт, и без сброса новая страница открылась бы с середины.
      //
      // Якорь в адресе — исключение: там прокруткой распоряжается он.
      el.scrollTop = 0;
    }

    return () => {
      stop();
      document.removeEventListener("click", remember, { capture: true });
      window.removeEventListener("pagehide", remember);
    };
  }, [pathname, ref]);
}
