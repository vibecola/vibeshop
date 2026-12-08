"use client";

import { useEffect, useRef, useState } from "react";

import { useMainScrolled } from "./useMainScrolled";

/** Метку ставит страница сразу за карточкой видимости — см. `PROFILE_MARK`. */
export const PROFILE_MARK = "data-profile-visibility-end";

/**
 * Липкая полоса профиля на телефоне — одна на два состояния.
 *
 * Мобильной шапки кабинета на этом экране нет: `CabinetChrome` не рисует её
 * там, где задана нижняя панель, а `/profile` и `/expert/profile` в панели
 * закреплены. Логотип и имя она показывала на всех остальных экранах, и без
 * неё профиль оказался единственным местом кабинета, где не написано, чей он.
 * Полоса возвращает ровно это и ничего больше.
 *
 * Полоса одна на оба профиля — компании и специалиста. Вопрос у них общий
 * («чей это профиль и виден ли он»), а различаются картинка (логотип квадратом
 * против круглого портрета) и запасная подпись, и это `shape` с `fallback`, а
 * не вторая копия: скопированную полосу пришлось бы чинить дважды каждый раз,
 * когда сместится липкий верх.
 *
 * Пока страница не прокручена, полоса прозрачная и стоит над заголовком; уехал
 * заголовок — она же липнет к верху, получает фон, границу и размытие. Двумя
 * полосами это разъехалось бы на первой же правке отступа, как и на
 * `/products`.
 *
 * Сигналов два, и у каждого своя работа:
 *
 *  • фон — как только под полосой что-то поехало (`useMainScrolled`), иначе
 *    содержимое уезжало бы под прозрачную полосу;
 *  • состояние публикации — только когда карточка видимости ушла под неё
 *    (`showState`). Иначе бейдж и карточка говорили бы одно и то же в
 *    шестидесяти пикселях друг от друга, ровно как это было в шапке заказа.
 */
export function ProfileTopBar({
  name,
  logo,
  published,
  ready,
  shape = "square",
  fallback = "Профиль компании",
}: {
  name: string;
  logo: string | null;
  published: boolean;
  /** Форма загружена: до этого метки в разметке ещё нет. */
  ready: boolean;
  /**
   * Логотип компании — квадрат со скруглением, портрет специалиста — круг.
   * Круглый логотип обрезал бы углы вывески, квадратный портрет в кабинете
   * специалиста разошёлся бы с круглым аватаром в шапке сайдбара.
   */
  shape?: "square" | "circle";
  /** Чем подписать полосу, пока имя не приехало. */
  fallback?: string;
}) {
  const scrolled = useMainScrolled();
  const showState = usePastVisibilityCard(ready);
  const initials = initialsOf(name);
  const round = shape === "circle" ? "rounded-full" : "rounded-[9px]";

  return (
    <header
      data-testid="profile-top-bar"
      data-stuck={scrolled ? "yes" : "no"}
      className={`sticky top-0 z-30 -mx-4 flex items-center gap-2.5 border-b px-4 py-2 transition-colors duration-base ease-out md:hidden ${
        scrolled
          ? "border-gray-200 bg-background-light/85 backdrop-blur-lg backdrop-saturate-150"
          : "border-transparent bg-background-light"
      }`}
    >
      {logo ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={logo}
          alt=""
          className={`size-8 shrink-0 border border-gray-200 bg-white ${round} ${
            shape === "circle" ? "object-cover" : "object-contain"
          }`}
        />
      ) : (
        <span
          aria-hidden="true"
          className={`flex size-8 shrink-0 items-center justify-center bg-neutral-text text-[13px] font-bold tracking-wide text-white ${round}`}
        >
          {initials}
        </span>
      )}

      <span className="min-w-0 flex-1 truncate text-[15px] font-bold tracking-[-0.01em] text-neutral-text">
        {name || fallback}
      </span>

      <span
        className={`flex h-[30px] shrink-0 items-center gap-1.5 rounded-full pl-2.5 pr-3 text-xs font-bold transition-opacity duration-base ease-out ${
          published
            ? "bg-emerald-50 text-emerald-600"
            : "bg-gray-100 text-neutral-text-secondary"
        } ${showState ? "opacity-100" : "pointer-events-none opacity-0"}`}
        aria-hidden={!showState}
      >
        <span
          className={`size-[7px] rounded-full ${
            published ? "bg-emerald-500" : "bg-gray-400"
          }`}
        />
        {published ? "Опубликован" : "Скрыт"}
      </span>
    </header>
  );
}

/**
 * Ушла ли карточка видимости под полосу.
 *
 * Порогом служит сама метка, а не число: высота полосы записана в её классах,
 * и повторить её здесь значило бы держать одну высоту в двух местах — ровно та
 * ошибка, которую уже ловили на заказах и в карточке товара.
 */
function usePastVisibilityCard(ready: boolean): boolean {
  const [past, setPast] = useState(false);
  const seen = useRef(false);

  useEffect(() => {
    if (!ready) return;
    const mark = document.querySelector(`[${PROFILE_MARK}]`);
    if (!mark) return;
    seen.current = false;
    const observer = new IntersectionObserver(
      ([entry]) => {
        // Первое срабатывание приходит сразу после подписки и сообщает о
        // текущем положении. Пока метка ни разу не была видна, «не видна»
        // означает «страница ещё не разложилась», а не «уехала вверх».
        if (entry.isIntersecting) seen.current = true;
        setPast(seen.current && !entry.isIntersecting);
      },
      { root: document.querySelector("main"), threshold: 0 },
    );
    observer.observe(mark);
    return () => observer.disconnect();
  }, [ready]);

  return past;
}

/**
 * Заглушка вместо логотипа — две буквы названия, а не значок магазина: значок
 * одинаков у всех компаний, а буквы отличают эту от соседней в списке вкладок.
 */
function initialsOf(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (!words.length) return "?";
  const letters = words.length > 1 ? words[0][0] + words[1][0] : words[0].slice(0, 2);
  return letters.toUpperCase();
}
