"use client";

/**
 * Поведение длинных статических документов + переходы между ними без перезагрузки.
 *
 * Раньше это были инлайновые скрипты сразу после разметки: они видели DOM без
 * ожидания гидратации, а каждый переход по ссылке был полной перезагрузкой, так
 * что скрипт заново выполнялся на новой странице. Как только переходы стали
 * клиентскими, это перестало работать: инлайновый скрипт из RSC-ответа при
 * client-side навигации не выполняется. Поэтому поведение переехало сюда, в
 * эффекты, и перезапускается на каждый pathname.
 *
 * Сам текст документа остаётся серверным (LegalDocument): строка HTML не
 * передаётся сюда пропсом, иначе она уехала бы к клиенту дважды — разметкой и
 * ещё раз во flight-пейлоаде. Этот компонент работает с уже отрисованным DOM,
 * ровно как прежние скрипты.
 */

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { PUBLIC_PAGES } from "@/lib/public-pages";

/**
 * Пути, которые обслуживает этот сервис. Ссылку на что-то другое (кабинет,
 * `/get`, внешний домен) перехватывать нельзя — там router.push отдал бы 404
 * вместо того, чтобы отпустить запрос в nginx.
 */
const OWN_ROUTES = new Set(Object.keys(PUBLIC_PAGES));

function isOwnRoute(a: HTMLAnchorElement): string | null {
  // Только абсолютные пути: "#s1", "mailto:", "https://" и относительные — мимо.
  const href = a.getAttribute("href");
  if (!href || !href.startsWith("/")) return null;
  if (a.target && a.target !== "_self") return null;
  if (a.hasAttribute("download")) return null;
  const url = new URL(href, window.location.origin);
  return OWN_ROUTES.has(url.pathname) ? url.pathname + url.search + url.hash : null;
}

/** Оглавление: подсветка активного раздела, плавная прокрутка, закрытие списка. */
function setupToc(): () => void {
  const tocLinks = Array.from(document.querySelectorAll<HTMLAnchorElement>("#toc-list a"));
  const sections = Array.from(document.querySelectorAll<HTMLElement>(".legal-section[id]"));
  if (!tocLinks.length || !sections.length) return () => {};

  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        const id = entry.target.id;
        tocLinks.forEach((a) => {
          a.classList.toggle("active", a.getAttribute("href") === `#${id}`);
        });
      });
    },
    { rootMargin: "-20% 0px -75% 0px" },
  );
  sections.forEach((s) => observer.observe(s));

  const anchors = Array.from(document.querySelectorAll<HTMLAnchorElement>('a[href^="#s"]'));
  const onAnchorClick = (e: Event) => {
    e.preventDefault();
    const href = (e.currentTarget as HTMLAnchorElement).getAttribute("href");
    const target = href ? document.querySelector(href) : null;
    if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  anchors.forEach((a) => a.addEventListener("click", onAnchorClick));

  const onDocClick = (e: MouseEvent) => {
    const dd = document.getElementById("toc-dropdown");
    const target = e.target as Element | null;
    if (dd && dd.classList.contains("open") && !target?.closest(".legal-toc-mobile")) {
      dd.classList.remove("open");
    }
  };
  document.addEventListener("click", onDocClick);

  return () => {
    observer.disconnect();
    anchors.forEach((a) => a.removeEventListener("click", onAnchorClick));
    document.removeEventListener("click", onDocClick);
  };
}

/**
 * Переключатель RU/EN на /delete-account: страницу читают в том числе ревьюеры
 * сторов, поэтому английская версия здесь не украшение.
 */
function setupLang(): () => void {
  const KEY = "delete_account_lang";
  const buttons = Array.from(document.querySelectorAll<HTMLButtonElement>(".lang-switch button"));
  if (!buttons.length) return () => {};

  const apply = (lang: string) => {
    document.querySelector(".legal-root")?.classList.toggle("lang-en", lang === "en");
    document.querySelectorAll<HTMLElement>("[data-lang]").forEach((el) => {
      el.style.display = el.getAttribute("data-lang") === lang ? "" : "none";
    });
    buttons.forEach((b) => b.classList.toggle("active", b.getAttribute("data-set-lang") === lang));
    try {
      localStorage.setItem(KEY, lang);
    } catch {
      /* приватный режим — переключатель всё равно работает, просто без памяти */
    }
  };

  let saved: string | null = null;
  try {
    saved = localStorage.getItem(KEY);
  } catch {
    /* см. выше */
  }
  const initial = saved || ((navigator.language || "").toLowerCase().startsWith("ru") ? "ru" : "en");

  const handlers = buttons.map((b) => {
    const h = () => apply(b.getAttribute("data-set-lang") || "ru");
    b.addEventListener("click", h);
    return h;
  });

  apply(initial);

  return () => {
    buttons.forEach((b, i) => b.removeEventListener("click", handlers[i]));
  };
}

const SETUP = {
  toc: setupToc,
  lang: setupLang,
  none: null,
} as const;

export type LegalBehaviourKind = keyof typeof SETUP;

export function LegalBehaviour({ behaviour }: { behaviour: LegalBehaviourKind }) {
  const router = useRouter();
  const pathname = usePathname();

  // Поведение документа. pathname в зависимостях — при переходе между двумя
  // легальными страницами разметка меняется, а компонент может остаться тем же.
  useEffect(() => {
    const setup = SETUP[behaviour];
    return setup ? setup() : undefined;
  }, [behaviour, pathname]);

  // Переходы без перезагрузки. Ссылки живут внутри строки HTML, поэтому
  // next/link к ним не применить — перехватываем клик.
  useEffect(() => {
    const prefetched = new Set<string>();

    const onClick = (e: MouseEvent) => {
      if (e.defaultPrevented || e.button !== 0) return;
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = (e.target as Element | null)?.closest?.("a");
      if (!a) return;
      const to = isOwnRoute(a as HTMLAnchorElement);
      if (!to) return;
      e.preventDefault();
      router.push(to);
    };

    // Предзагрузка по наведению — то, что next/link делает сам. Без неё переход
    // «без перезагрузки» всё равно ждал бы сеть после клика.
    const onOver = (e: Event) => {
      const a = (e.target as Element | null)?.closest?.("a");
      if (!a) return;
      const to = isOwnRoute(a as HTMLAnchorElement);
      if (!to || prefetched.has(to)) return;
      prefetched.add(to);
      router.prefetch(to);
    };

    document.addEventListener("click", onClick);
    document.addEventListener("pointerover", onOver);
    document.addEventListener("focusin", onOver);
    return () => {
      document.removeEventListener("click", onClick);
      document.removeEventListener("pointerover", onOver);
      document.removeEventListener("focusin", onOver);
    };
  }, [router]);

  return null;
}
