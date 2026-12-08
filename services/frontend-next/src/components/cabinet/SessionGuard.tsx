"use client";

import { type MouseEvent, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { Icon, type IconName } from "@/components/icons";
import {
  closeSession,
  lastRefreshAt,
  logoutAndLeave,
  subscribeSession,
  tryRefreshToken,
  watchAuthSignals,
} from "@/lib/auth-client";

import { BottomSheet } from "./BottomSheet";

/**
 * Сессия кабинета: обновление куки по расписанию и окно, когда обновлять
 * стало нечего.
 *
 * Оба дела в одном компоненте намеренно. Это один вопрос — жива ли сессия и что
 * с этим делать, — и разведённые по двум файлам таймер и окно означали бы две
 * подписки на один сигнал и два ответа на «что сейчас с сессией».
 *
 * Стоит в `CabinetChrome`, то есть ровно один раз на экран и во всех трёх
 * кабинетах: у компании, у специалиста и в админке. На публичной половине его
 * нет, и это правильно — гостю нечего продлевать, а на форме входа окно
 * «войдите снова» стояло бы поверх формы входа.
 */

/**
 * Как часто обновлять куку заранее.
 *
 * Access-токен живёт час (`ACCESS_TOKEN_EXPIRE_MINUTES` в конфиге api-server),
 * и 45 минут оставляют четверть часа запаса. Запас нужен, потому что точки
 * отсчёта у нас нет: кука HttpOnly, браузер её не читает, а отметка в
 * localStorage говорит про последнее обновление, а не про выдачу при входе.
 * Ошибка в эту сторону ничем не грозит: обновление раньше срока — обычная
 * ротация, её сервер ждёт. **Число обязано остаться меньше серверного**, иначе
 * расписание перестаёт что-либо значить.
 *
 * Обновление по расписанию не отменяет обновления на 401: сюда не попадают
 * вкладка в спящем ноутбуке и телефон с закрытым экраном. Оно убирает другое —
 * первое действие человека после часа тишины, которое иначе стоит лишнего
 * круга 401 → refresh → повтор, а на экране поиска просто падает.
 */
const REFRESH_EVERY_MS = 45 * 60_000;

/**
 * Пауза после неудачного обновления.
 *
 * Считать следующий срок от отметки нельзя: отметку пишет только успех, и после
 * отказа расписание требовало бы повторить немедленно, то есть долбить лежащий
 * api-server раз в секунду.
 */
const RETRY_MS = 60_000;

/** Ближе этого не планируем: иначе просроченная отметка даёт нулевую паузу. */
const MIN_DELAY_MS = 1_000;

function nextDelay(): number {
  const last = lastRefreshAt();
  // Отметки нет — эта вкладка только открылась, а страница за гейтом уже
  // отрисовалась, значит кука была жива секунду назад. Отсчёт от этого момента.
  if (!last) return REFRESH_EVERY_MS;
  const due = last + REFRESH_EVERY_MS - Date.now();
  return Math.min(REFRESH_EVERY_MS, Math.max(MIN_DELAY_MS, due));
}

/**
 * Почему сессии больше нет.
 *
 * `expired` вывела сама вкладка: сервер дважды отказал в обновлении. Два других
 * пришли из соседней вкладки, и они точнее: там человек сам вышел или сам
 * вошёл в другой аккаунт. Поэтому поверх них `expired` не ставится. После
 * выхода обновление и правда откажет, но причина уже известна, и называть её
 * «сессия закончилась» было бы шагом назад.
 */
type Notice = "expired" | "signed-out" | "switched";

type Props = {
  /** Чей это кабинет. `null` — неизвестно: см. `watchAuthSignals`. */
  userId: number | null;
};

export function SessionGuard({ userId }: Props) {
  const [notice, setNotice] = useState<Notice | null>(null);
  // Что показывать, пока окно уезжает: стерев текст вместе с `notice`, мы бы
  // увели пустую рамку. Тот же приём, что у `ConfirmDialog`.
  const [shown, setShown] = useState<Notice | null>(null);
  // Состояние читают обработчики, а не рисование, поэтому ссылка, а не
  // зависимость эффекта: пересоздавать расписание на каждую смену значит
  // терять уже отсчитанный срок.
  const noticeRef = useRef<Notice | null>(null);

  useEffect(
    () =>
      subscribeSession((state) => {
        const current = noticeRef.current;
        let next: Notice | null;
        if (state === "alive") next = null;
        else if (state === "expired") next = current && current !== "expired" ? current : "expired";
        else next = state;
        noticeRef.current = next;
        setNotice(next);
        if (next) setShown(next);
      }),
    [],
  );

  useEffect(() => watchAuthSignals(userId), [userId]);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const plan = (delay: number) => {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => void tick(), delay);
    };

    const tick = async () => {
      const result = await tryRefreshToken();
      if (stopped) return;
      // На `expired` следующего срока нет: сервер снял куки, предъявлять
      // больше нечего, и таймер здесь превратил бы открытую вкладку в фоновый
      // опрос до утра. Остаётся возврат на вкладку — см. ниже.
      if (result === "expired") return;
      plan(result === "ok" ? nextDelay() : RETRY_MS);
    };

    plan(nextDelay());

    // Возврат на вкладку — единственное, что ловит уснувший ноутбук и телефон с
    // погашенным экраном: таймеры там не идут, и по возвращении срок обновления
    // уже прошёл. `nextDelay` в этом случае вернёт минимум и обновит куку сразу.
    //
    // С открытым окном `expired` — тоже, и это не то же самое действие. Пока
    // вкладка стояла в стороне, в соседней могли войти заново, и тогда сессия
    // здесь уже живая: окну место только на мёртвой. Расписание при удаче
    // встаёт обратно само — `tick` ставит следующий срок по ответу.
    //
    // После выхода и чужого входа не пробуем: ответ известен, а вход под своим
    // человеком придёт сигналом из той вкладки, где он случился.
    const onVisible = () => {
      if (document.visibilityState !== "visible") return;
      if (noticeRef.current === "expired") {
        void tick();
        return;
      }
      if (noticeRef.current) return;
      plan(nextDelay());
    };
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  // Порталом в конец `<body>`: окно обязано стоять над всем кабинетом, включая
  // выехавший сайдбар и открытое подтверждение. Слой у них у всех один (z-50), и
  // при равном слое выше тот, кто позже в документе.
  if (!shown) return null;
  return createPortal(<SessionNotice open={notice !== null} notice={shown} />, document.body);
}

const COPY: Record<Notice, { title: string; text: string; icon: IconName }> = {
  expired: {
    title: "Сессия закончилась",
    text: "Войдите снова, чтобы продолжить работу.",
    icon: "warning",
  },
  "signed-out": {
    title: "Вы вышли из аккаунта",
    text: "Это сделано в другой вкладке. Войдите снова, чтобы продолжить работу.",
    icon: "logout",
  },
  switched: {
    title: "Вы вошли в другой аккаунт",
    text: "Это сделано в другой вкладке. Обновите страницу, чтобы продолжить.",
    icon: "manage_accounts",
  },
};

/** Закрыть нельзя ничем: см. комментарий к `SessionNotice`. */
function stay() {}

/** Клик, которым браузер сам откроет новую вкладку или окно. */
function isForeignClick(event: MouseEvent<HTMLAnchorElement>): boolean {
  return (
    event.defaultPrevented ||
    event.button !== 0 ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey ||
    event.altKey
  );
}

const SECONDARY =
  "flex h-12 flex-1 items-center justify-center rounded-lg border border-[#d1d5db] bg-white px-3 text-[15px] font-bold text-gray-700 transition-colors hover:bg-gray-50";
const PRIMARY =
  "flex h-12 flex-1 items-center justify-center rounded-lg bg-primary px-3 text-[15px] font-bold text-white transition-colors hover:bg-primary-dark";

/**
 * Окно вместо увода на /login.
 *
 * Уводить самим нельзя: человек в этот момент может дописывать описание товара
 * или ответ в поддержку, и переход стёр бы набранное без спроса. Окно оставляет
 * текст на месте и оставляет решение за ним.
 *
 * Снять окно нельзя: без сессии каждая кнопка под ним ответила бы «Не
 * авторизован». Раньше это была полоса сверху, и по кабинету продолжали ходить,
 * собирая отказы. Зато для набранного текста есть «Войти в новой вкладке»: там
 * человек входит, эта вкладка получает сигнал и закрывает окно сама.
 *
 * Ссылки обычные, а не роутером: полная перезагрузка заодно чистит всё, что
 * успело протухнуть в памяти вкладки, — кэш ключей поиска, состояние сокета,
 * загруженные списки. `href` настоящий: он и без скрипта ведёт куда обещает.
 *
 * На `expired` вход сперва закрывает текущую сессию, и без этого кнопка не
 * работала вовсе: страница входа уводит обратно любого, кому `/api/users/me`
 * ответил 200, а полумёртвая сессия отвечает именно так — access ещё жив,
 * продлевать его больше нечем. После выхода в соседней вкладке закрывать уже
 * нечего. После чужого входа закрывать НЕЛЬЗЯ: куки теперь того аккаунта, и
 * выход разлогинил бы его. Там единственная кнопка — перезагрузка, и гейт сам
 * решит, куда вести новый аккаунт.
 */
function SessionNotice({ open, notice }: { open: boolean; notice: Notice }) {
  const [next, setNext] = useState("/");

  useEffect(() => {
    setNext(`${window.location.pathname}${window.location.search}`);
  }, []);

  const href = `/login?next=${encodeURIComponent(next)}`;
  const copy = COPY[notice];
  const closesFirst = notice === "expired";

  const enterHere = (event: MouseEvent<HTMLAnchorElement>) => {
    // Чужие клики (средним, с Ctrl или Cmd) открывают ссылку в новой вкладке, и
    // выход из аккаунта в текущей был бы для человека полной неожиданностью.
    if (!closesFirst || isForeignClick(event)) return;
    event.preventDefault();
    void logoutAndLeave(href);
  };

  const enterInNewTab = (event: MouseEvent<HTMLAnchorElement>) => {
    if (!closesFirst || event.defaultPrevented || event.button !== 0) return;
    event.preventDefault();
    // Вкладку открываем сразу, прямо на нажатии, а адрес даём после выхода.
    // Открытую после `await` браузер счёл бы всплывающим окном и заблокировал.
    const tab = window.open("", "_blank");
    void closeSession().then(() => {
      if (!tab) {
        window.open(href, "_blank", "noopener");
        return;
      }
      tab.opener = null;
      tab.location.href = href;
    });
  };

  return (
    <BottomSheet
      open={open}
      onClose={stay}
      dismissible={false}
      title={copy.title}
      footer={
        notice === "switched" ? (
          <button type="button" onClick={() => window.location.reload()} className={PRIMARY}>
            Обновить страницу
          </button>
        ) : (
          // На телефоне столбиком: «Войти в новой вкладке» в половину ширины
          // не помещается. Главная кнопка нижней, ближе к большому пальцу.
          <div className="flex flex-col gap-2.5 md:flex-row">
            <a
              href={href}
              target="_blank"
              rel="noopener"
              onClick={enterInNewTab}
              className={SECONDARY}
            >
              Войти в новой вкладке
            </a>
            <a href={href} onClick={enterHere} className={PRIMARY}>
              Войти
            </a>
          </div>
        )
      }
    >
      <div className="flex items-start gap-3">
        <Icon name={copy.icon} className="shrink-0 text-2xl text-amber-500" />
        <div className="space-y-2 text-sm leading-relaxed text-gray-700">
          <p>{copy.text}</p>
          {notice === "switched" ? null : (
            <p className="text-neutral-text-secondary">
              Если войти в новой вкладке, набранный здесь текст останется на месте.
            </p>
          )}
        </div>
      </div>
    </BottomSheet>
  );
}
