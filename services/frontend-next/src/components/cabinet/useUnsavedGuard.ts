"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef } from "react";

import { useConfirm } from "@/components/ui/ConfirmDialog";

/**
 * Защита от ухода с несохранёнными правками — одна на все формы кабинета и
 * админки.
 *
 * **Своя шторка везде, где уход начинает сайт, а не браузер.** Выходов четыре,
 * и ловит их каждый своим способом:
 *
 * - клик по ссылке — перехват на фазе погружения, до `next/link`;
 * - уход, который начинает наш код (кнопка «Отмена», «Создать новый товар»,
 *   жест нижней панели), — `request`, `confirmLeave` и `requestLeave` ниже;
 * - «Назад» и «Вперёд» внутри приложения — Navigation API: такой переход не
 *   выгружает документ, и `beforeunload` на него не срабатывает вовсе, то есть
 *   без этого правка терялась молча;
 * - закрытие вкладки, перезагрузка, адрес, набранный руками, — `beforeunload`.
 *
 * Последнее — единственное место, где остаётся окно браузера. Своё окно там
 * показать нельзя: браузеры не дают странице ничего, кроме разрешения
 * спросить своим диалогом, чтобы сайт не мог запереть человека у себя.
 *
 * Навигационного API нет в части браузеров. Там «Назад» внутри приложения
 * уходит без вопроса, как уходил и раньше: отмена обычного `popstate` ломала
 * бы историю, возвращая запись, которую браузер уже снял.
 *
 * **Ушли, ответив «Покинуть», — ушли роутером.** Переход через адресную строку
 * поднимал `beforeunload`, и браузер спрашивал второй раз сразу после нашей
 * шторки. Весь сайт на Next, и уводить документ целиком незачем.
 *
 * Перехват ссылок намеренно узкий: только левая кнопка без модификаторов и
 * только ссылка внутри сайта. Ctrl+клик открывает новую вкладку и эту страницу
 * не трогает, а `target="_blank"` (ссылка «открыть PDF») — тем более.
 *
 * Вопрос задаёт сам хук, а не вызывающий: у пяти форм это была одна и та же
 * шторка пятью копиями.
 */

type NavigateEvent = Event & {
  navigationType: "push" | "replace" | "reload" | "traverse";
  cancelable: boolean;
  hashChange: boolean;
  destination: { key: string; sameDocument: boolean };
};

type NavigationLike = EventTarget & {
  traverseTo: (key: string) => unknown;
};

function navigationApi(): NavigationLike | null {
  return (window as unknown as { navigation?: NavigationLike }).navigation ?? null;
}

/**
 * Кто сейчас держит несохранённое. Модульный, а не в компоненте: так до вопроса
 * дотягивается код, который саму форму не видит, — нижняя панель кабинета и
 * панель вариантов товара.
 *
 * Список, а не одно место: сторожей на экране бывает несколько (у приоритета
 * специалистов две доски, по роли, и обе могут держать правку). Спрашивает
 * последний взведённый, остальные молчат: иначе на один клик вышло бы два
 * вопроса подряд. Когда он успокаивается, отвечать снова начинает предыдущий.
 */
const armed: ((href: string) => void)[] = [];
const top = () => armed[armed.length - 1];

/**
 * Вопрос без адреса — для ухода, который делает не роутер.
 *
 * Переключатель аккаунтов (`AccountSwitcher`) уходит полной загрузкой, и
 * куки к этому моменту уже чужие. Спросить в `beforeunload` значит спросить
 * поздно: «Остаться» оставило бы форму прежнего аккаунта работать под кукой
 * нового. Поэтому вопрос задаётся до запроса, и на «Покинуть» защита
 * снимается — второго, браузерного окна на перезагрузке не будет.
 */
const confirms = new Map<(href: string) => void, () => Promise<boolean>>();

/** Есть ли сейчас кому задать этот вопрос. */
export function isLeaveGuarded(): boolean {
  return armed.length > 0;
}

export function confirmLeaveHere(): Promise<boolean> {
  const ask = top();
  const confirm = ask ? confirms.get(ask) : undefined;
  return confirm ? confirm() : Promise.resolve(true);
}

/**
 * Можно ли уйти по адресу прямо сейчас. `false` — на экране несохранённое, и
 * вопрос уже задан: уйдёт по ответу сама форма, звать роутер не нужно.
 */
export function requestLeave(href: string): boolean {
  const ask = top();
  if (!ask) return true;
  ask(href);
  return false;
}

export function useUnsavedGuard(dirty: boolean) {
  const router = useRouter();
  const confirm = useConfirm();
  const bypass = useRef(false);
  const dirtyRef = useRef(dirty);
  useEffect(() => {
    dirtyRef.current = dirty;
  }, [dirty]);

  // «Назад» может вернуть страницу из кэша браузера вместе с поднятым флагом,
  // и защита тогда молчала бы на новой правке.
  useEffect(() => {
    const onPageShow = () => {
      bypass.current = false;
    };
    window.addEventListener("pageshow", onPageShow);
    return () => window.removeEventListener("pageshow", onPageShow);
  }, []);

  /** Спросить; на «Покинуть» защита снимается до ухода. */
  const confirmLeave = useCallback(async (): Promise<boolean> => {
    if (!dirtyRef.current || bypass.current) return true;
    const ok = await confirm({
      title: "Несохранённые изменения",
      message: "Всё, что вы изменили на этой странице, будет потеряно.",
      confirmLabel: "Покинуть",
      cancelLabel: "Остаться",
      danger: true,
      icon: "warning",
    });
    if (ok) bypass.current = true;
    return ok;
  }, [confirm]);

  /** Уйти, не спрашивая: вопрос уже задан или задавать его не о чем. */
  const leave = useCallback(
    (href: string) => {
      bypass.current = true;
      router.push(href);
    },
    [router],
  );

  /** Уйти, спросив, если есть что терять. */
  const request = useCallback(
    async (href: string) => {
      if (await confirmLeave()) leave(href);
    },
    [confirmLeave, leave],
  );

  useEffect(() => {
    if (!dirty) return;

    function onBeforeUnload(event: BeforeUnloadEvent) {
      if (bypass.current) return;
      event.preventDefault();
      event.returnValue = "";
    }

    const ask = (href: string) => void request(href);

    function onClick(event: MouseEvent) {
      if (bypass.current || top() !== ask) return;
      if (event.defaultPrevented) return;
      if (event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;

      const link = (event.target as HTMLElement | null)?.closest?.("a");
      if (!link) return;

      const href = link.getAttribute("href");
      if (!href || href.startsWith("#")) return;
      if (link.target && link.target !== "_self") return;
      if (link.hasAttribute("download")) return;

      const url = new URL(href, window.location.href);
      if (url.origin !== window.location.origin) return;
      if (url.pathname === window.location.pathname) return;

      // `stopPropagation` обязателен: React слушает на корне, ниже документа,
      // и без него `next/link` успел бы увести сам.
      event.preventDefault();
      event.stopPropagation();
      void request(url.pathname + url.search);
    }

    const nav = navigationApi();
    function onNavigate(raw: Event) {
      const event = raw as NavigateEvent;
      if (bypass.current || top() !== ask) return;
      if (event.navigationType !== "traverse" || event.hashChange) return;
      // Уход на другой документ спросит `beforeunload`, отменять его здесь
      // значило бы спросить дважды.
      if (!event.destination.sameDocument || !event.cancelable) return;
      event.preventDefault();
      const key = event.destination.key;
      void confirmLeave().then((ok) => {
        if (ok) nav?.traverseTo(key);
      });
    }

    armed.push(ask);
    confirms.set(ask, confirmLeave);

    window.addEventListener("beforeunload", onBeforeUnload);
    document.addEventListener("click", onClick, true);
    nav?.addEventListener("navigate", onNavigate);
    return () => {
      const at = armed.indexOf(ask);
      if (at >= 0) armed.splice(at, 1);
      confirms.delete(ask);
      window.removeEventListener("beforeunload", onBeforeUnload);
      document.removeEventListener("click", onClick, true);
      nav?.removeEventListener("navigate", onNavigate);
    };
  }, [dirty, request, confirmLeave]);

  return { leave, request, confirmLeave };
}
