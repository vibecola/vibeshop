"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useAnalyticsScope } from "./scope";

/**
 * Три состояния, в которых на экране нет чисел, и все три разные.
 *
 * «Аналитика лежит», «данных за период нет» и «загружается» нельзя рисовать
 * одинаково: первое — про нас, и повторяет запрос сама страница, второе — про
 * компанию и требует опубликовать товары или взять период шире, третье не
 * требует ничего. Показать вместо любого из них нули значило бы соврать самым
 * убедительным образом.
 */

function Placeholder({
  icon,
  title,
  text,
  children,
}: {
  icon: string;
  title: string;
  text: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-neutral-border bg-white px-8 py-12 text-center">
      <span className="material-symbols-outlined text-[44px] text-neutral-text-secondary">
        {icon}
      </span>
      <h2 className="text-xl font-bold text-neutral-text">{title}</h2>
      <p className="max-w-[520px] text-sm leading-relaxed text-neutral-text-secondary">
        {text}
      </p>
      {children}
    </div>
  );
}

/**
 * Печать сбоя аналитики в консоль — один раз на один сбой, а не на попытку.
 *
 * Заглушка ниже перепроверяет связь сама, поэтому один лежащий сервис отчётов
 * печатал бы одно и то же сообщение каждые несколько секунд до конца дня: в
 * dev это всплывающий оверлей Next поверх экрана, в проде — заваленная консоль
 * и хлебные крошки Sentry, в которых не видно ничего, кроме этого повтора.
 * Считать интересным стоит переход «работало → перестало»; всё, что после
 * него, — та же самая новость.
 */
export function useFailureLog() {
  const reported = useRef(false);
  return useMemo(
    () => ({
      failed(error: unknown) {
        if (reported.current) return;
        reported.current = true;
        console.error("analytics:", error);
      },
      /** Сервис ответил — следующий сбой снова стоит напечатать. */
      recovered() {
        reported.current = false;
      },
    }),
    [],
  );
}

/**
 * Пауза перед первой перепроверкой и потолок, до которого она растёт.
 *
 * Сервис отчётов лежит не мгновение: если он не ответил, он с большой
 * вероятностью не ответит и через секунду, а страница у менеджера открыта весь
 * день. Поэтому шаг удваивается — первая проверка почти сразу, дальше реже,
 * и упирается в полминуты: это ожидание, которое человек ещё не замечает, и
 * нагрузка, которой лежащий сервис уже не замечает.
 */
const FIRST_DELAY_MS = 1000;
const MAX_DELAY_MS = 30000;

/**
 * «Аналитика недоступна» без кнопки «Обновить».
 *
 * Кнопка перекладывала на человека работу, которую страница делает сама: он
 * всё равно жал её вслепую, не зная, вернулся ли сервис. Пока эта заглушка на
 * экране, она сама зовёт загрузчик страницы; удачный ответ снимает `failed`,
 * заглушка размонтируется и таймер уходит вместе с ней — отдельного «стоп» тут
 * не нужно по построению.
 *
 * Скрытая вкладка не опрашивается вовсе: смотреть на числа там некому, а
 * возврат на вкладку сразу же начинает цикл заново с первой паузы.
 */
export function Unavailable({ onRetry }: { onRetry: () => void | Promise<void> }) {
  // Колбэк у вызывающих страниц новый на каждый рендер (он замыкает период и
  // сортировку), а цикл перезапускать из-за этого нельзя — иначе каждая
  // проверка сбрасывала бы выдержку в ноль.
  const latest = useRef(onRetry);
  useEffect(() => {
    latest.current = onRetry;
  });

  const [checking, setChecking] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let delay = FIRST_DELAY_MS;

    const schedule = () => {
      if (cancelled) return;
      timer = setTimeout(() => void tick(), delay);
    };

    const tick = async () => {
      if (cancelled) return;
      // Ничего не планируем: вкладку вернут — обработчик ниже начнёт заново.
      if (document.hidden) return;
      setChecking(true);
      try {
        // Загрузчики страниц гасят свои ошибки сами и поднимают `failed`;
        // если что-то всё же прилетело — следующая попытка всё равно по
        // таймеру, и терять цикл из-за одного исключения незачем.
        await latest.current();
      } catch {
        /* пусто */
      }
      if (cancelled) return;
      setChecking(false);
      delay = Math.min(delay * 2, MAX_DELAY_MS);
      schedule();
    };

    const onVisibility = () => {
      if (cancelled || document.hidden) return;
      clearTimeout(timer);
      delay = FIRST_DELAY_MS;
      schedule();
    };

    schedule();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelled = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  return (
    <Placeholder
      icon="cloud_off"
      title="Аналитика временно недоступна"
      text="Сервис отчётов не отвечает. Кабинет при этом работает: товары, заказы и профиль на месте. Числа вернутся вместе с сервисом, ничего не потеряется."
    >
      <p
        className="mt-2 flex items-center gap-2 text-sm text-neutral-text-secondary"
        role="status"
      >
        <span
          className={`material-symbols-outlined text-[20px] ${
            checking ? "animate-spin" : ""
          }`}
          aria-hidden="true"
        >
          {checking ? "progress_activity" : "schedule"}
        </span>
        Проверяем связь. Страница обновится сама, как только сервис ответит.
      </p>
    </Placeholder>
  );
}

export function NoData({ onWiden }: { onWiden: () => void }) {
  const { links } = useAnalyticsScope();

  return (
    <Placeholder
      icon="insights"
      title="За этот период данных ещё нет"
      text="Аналитика считает действия покупателей в мобильном приложении. Числа появятся через день-два после того, как товары начнут показываться в ленте и поиске."
    >
      <div className="mt-2 flex flex-wrap justify-center gap-2">
        {links.products ? (
          <a
            href={links.products}
            className="flex h-10 items-center rounded-lg bg-primary px-5 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
          >
            Опубликовать товары
          </a>
        ) : null}
        <button
          type="button"
          onClick={onWiden}
          className="h-10 rounded-lg border-[1.5px] border-neutral-border px-5 text-sm font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text"
        >
          Посмотреть 90 дней
        </button>
      </div>
    </Placeholder>
  );
}

/**
 * Заглушка на время загрузки — разной формы на телефоне и на широком экране.
 *
 * Форма скелетона это обещание: он говорит, что приедет на его место. Три
 * высоких прямоугольника в 390 точек обещают три экрана прокрутки чего-то
 * большого, а приезжает карточка со списком строк — и первый кадр после
 * загрузки читается как подмена, а не как появление. Поэтому на телефоне
 * скелетон повторяет то, что там правда будет: вкладки, кнопка сортировки и
 * строки списка с обложкой.
 */
export function Skeleton() {
  return (
    <div className="flex flex-col gap-6" aria-hidden="true">
      {/* Телефон */}
      <div className="animate-pulse rounded-xl border border-neutral-border bg-white md:hidden">
        <div className="p-5 pb-3">
          <div className="h-10 rounded-[10px] bg-[#f0f2f4]" />
          <div className="mt-2.5 h-11 rounded-[10px] bg-[#f4f6f7]" />
          <div className="mt-3 h-3 w-4/5 rounded bg-[#f4f6f7]" />
        </div>
        {/* Ровно та же геометрия, что у закрытой строки списка: обложка 48,
            отступы 16, две строки текста и число справа. */}
        {[0, 1, 2, 3].map((row) => (
          <div
            key={row}
            className="flex items-center gap-3 border-t border-[#f0f2f4] px-4 py-2.5"
          >
            <div className="size-12 shrink-0 rounded-lg bg-[#f0f2f4]" />
            <div className="min-w-0 flex-1">
              <div className="h-3 w-3/4 rounded bg-[#f0f2f4]" />
              <div className="mt-1.5 h-2.5 w-1/2 rounded bg-[#f4f6f7]" />
            </div>
            <div className="h-4 w-14 shrink-0 rounded bg-[#f0f2f4]" />
          </div>
        ))}
      </div>

      {/* Широкий экран */}
      <div className="hidden animate-pulse rounded-xl border border-neutral-border bg-white p-6 md:block">
        <div className="h-3.5 w-[200px] rounded bg-gray-200" />
        <div className="mt-4 h-13 w-[260px] rounded-lg bg-gray-200" />
        <div className="mt-6 h-[220px] rounded-lg bg-[#eef0f2]" />
      </div>
      <div className="hidden gap-6 md:grid lg:grid-cols-[1.35fr_1fr]">
        <div className="h-[360px] animate-pulse rounded-xl border border-neutral-border bg-white" />
        <div className="h-[360px] animate-pulse rounded-xl border border-neutral-border bg-white" />
      </div>
      <div className="hidden h-[320px] animate-pulse rounded-xl border border-neutral-border bg-white md:block" />
    </div>
  );
}
