"use client";

import { useEffect, useState } from "react";

import { Icon } from "@/components/icons";
import {
  KIND_LABEL,
  STATUS_LABEL,
  type AuthorKind,
  type TicketStatus,
} from "@/lib/support";

/**
 * Мелкие детали чата поддержки: плашки, галочки, разделители, фотографии.
 *
 * Всё это общее у кабинета и админки — обе стороны рисуют одну и ту же
 * переписку, отличаясь только тем, чьё сообщение считается своим. Держать по
 * копии на сторону значило бы повторить историю Jinja-половины, где галочек не
 * было вовсе, а «изменено» подписывалось в двух местах по-разному.
 */

/* ------------------------------------------------------------------ время */

/**
 * Время показывается местное, а не московское.
 *
 * Отчёты и заказы режут сутки по Москве намеренно — там число за день обязано
 * совпадать у всех. В переписке всё наоборот: человек сверяет «когда мне
 * ответили» со своими часами, и «14:32» по чужому поясу для компании из
 * Владивостока — это просто неверное время.
 *
 * Расхождения гидрации тут быть не может: чат целиком клиентский, сервер этих
 * строк не рисует.
 */
const TIME = new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" });
const DAY_MONTH = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long" });
const DAY_MONTH_YEAR = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  year: "numeric",
});
const SHORT_DATE = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short" });
const NUMERIC_DATE = new Intl.DateTimeFormat("ru-RU", {
  day: "2-digit",
  month: "2-digit",
  year: "2-digit",
});

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

/** Сколько суток назад: 0 — сегодня, 1 — вчера. */
function daysAgo(date: Date, now: Date): number {
  return Math.round((startOfDay(now) - startOfDay(date)) / 86_400_000);
}

/** Заголовок разделителя дат внутри ленты. */
export function dayLabel(iso: string, now = new Date()): string {
  const date = new Date(iso);
  const ago = daysAgo(date, now);
  if (ago === 0) return "Сегодня";
  if (ago === 1) return "Вчера";
  if (date.getFullYear() === now.getFullYear()) return DAY_MONTH.format(date);
  return DAY_MONTH_YEAR.format(date);
}

/**
 * Время в строке списка обращений. Сегодняшнее — часами, вчерашнее — словом,
 * прошлогоднее — цифрами: в колонке шириной в четыре символа «3 сентября 2025»
 * не помещается, а обрезать дату многоточием бессмысленно.
 */
export function listTime(iso: string, now = new Date()): string {
  const date = new Date(iso);
  const ago = daysAgo(date, now);
  if (ago === 0) return TIME.format(date);
  if (ago === 1) return "вчера";
  if (date.getFullYear() === now.getFullYear()) return SHORT_DATE.format(date);
  return NUMERIC_DATE.format(date);
}

/** Полная дата и время — для подписи «прочитано» и истории правок. */
export function fullMoment(iso: string, now = new Date()): string {
  const date = new Date(iso);
  return `${dayLabel(iso, now).toLowerCase()} в ${TIME.format(date)}`;
}

/* ------------------------------------------------------------------ плашки */

const STATUS_CLASS: Record<TicketStatus, string> = {
  new: "bg-primary/10 text-primary",
  in_progress: "bg-amber-100 text-amber-700",
  closed: "bg-gray-100 text-neutral-text-secondary",
};

export function StatusChip({ status }: { status: TicketStatus }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full px-2 py-0.5 text-[11px] font-bold leading-4 ${STATUS_CLASS[status]}`}
    >
      {STATUS_LABEL[status]}
    </span>
  );
}

const KIND_CLASS: Record<AuthorKind, string> = {
  company: "bg-primary/10 text-primary",
  expert: "bg-emerald-100 text-emerald-700",
  master: "bg-emerald-100 text-emerald-700",
  admin: "bg-gray-100 text-neutral-text-secondary",
  user: "bg-gray-100 text-neutral-text-secondary",
};

/** Кто написал — компания или специалист. Только в админской очереди. */
export function KindBadge({ kind }: { kind: AuthorKind }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded px-1.5 py-0.5 text-[11px] font-bold leading-4 ${KIND_CLASS[kind]}`}
    >
      {KIND_LABEL[kind]}
    </span>
  );
}

/** Число непрочитанных на строке списка и в шапке. */
export function UnreadBadge({ count }: { count: number }) {
  if (count <= 0) return null;
  return (
    <span className="flex h-5 min-w-5 shrink-0 items-center justify-center rounded-full bg-error-text px-1.5 text-[11px] font-bold text-white">
      {count > 99 ? "99+" : count}
    </span>
  );
}

/* ---------------------------------------------------------------- галочки */

export type TickState = "sending" | "sent" | "read";

/**
 * Галочки доставки — ровно три состояния, и все три означают разное.
 *
 * Часы: `POST` ещё не ответил, сообщение существует только в этой вкладке.
 * Одна галочка: сервер его принял. Две: собеседник дочитал до него
 * (`id <= peer_last_read_id`).
 *
 * Пока обращение никем не занято, `peer_last_read_id` приходит пустым, и двух
 * галочек не появляется в принципе — заглянувший в очередь администратор их не
 * ставит. Иначе автор решил бы, что его вопросом занялись, хотя обращение
 * по-прежнему ничьё.
 *
 * **Своего цвета у галочек нет, и не должно быть.** Стоят они всегда в своём
 * пузыре — а он синий, — и оба прежних цвета на нём не читались: серый
 * `neutral-text-secondary` терялся, а `text-primary` у прочитанного был ровно
 * цветом фона, то есть не виден вообще нигде и никогда. Поэтому здесь
 * `currentColor` и разная плотность: цвет держит пузырь, а состояние
 * отличается числом галочек в первую очередь и яркостью во вторую.
 *
 * Двойная галочка — это два наложенных значка со сдвигом, а не отдельный
 * контур: так расстояние между ними подчиняется размеру шрифта вместе со всем
 * остальным. Ширина коробки поэтому тоже разная: под одинокой галочкой в
 * коробке на две оставалась пустая дырка перед краем пузыря.
 */
export function Ticks({ state }: { state: TickState }) {
  if (state === "sending") {
    return <Icon name="schedule" title="Отправляется" className="text-[13px] opacity-70" />;
  }
  const read = state === "read";
  return (
    <span
      className={`relative inline-block h-[13px] ${read ? "w-[18px]" : "w-[13px] opacity-70"}`}
      role="img"
      aria-label={read ? "Прочитано" : "Отправлено"}
    >
      <Icon name="check" className="absolute left-0 top-0 text-[13px]" />
      {read ? <Icon name="check" className="absolute left-[5px] top-0 text-[13px]" /> : null}
    </span>
  );
}

/* ------------------------------------------------------------ разделители */

export function DaySeparator({ iso }: { iso: string }) {
  return (
    <div className="my-3 flex justify-center">
      <span className="rounded-full bg-neutral-text/5 px-3 py-1 text-[11px] font-bold text-neutral-text-secondary">
        {dayLabel(iso)}
      </span>
    </div>
  );
}

/**
 * Черта «Новые сообщения». Стоит на `unread_count` из карточки и уезжает
 * только вместе с отметкой о прочтении — не при первом же взгляде на экран.
 */
export function UnreadSeparator() {
  return (
    <div className="my-3 flex items-center gap-3" aria-label="Новые сообщения">
      <span className="h-px flex-1 bg-error-text/25" />
      <span className="text-[11px] font-bold uppercase tracking-wide text-error-text">
        Новые сообщения
      </span>
      <span className="h-px flex-1 bg-error-text/25" />
    </div>
  );
}

/** Служебная строка: «Обращение передано», «Обращение закрыто». */
export function SystemLine({ text }: { text: string }) {
  return (
    <div className="my-2 flex justify-center px-4">
      <span className="rounded-lg bg-neutral-text/5 px-3 py-1.5 text-center text-xs text-neutral-text-secondary">
        {text}
      </span>
    </div>
  );
}

/** «Печатает…» — три точки, которые действительно шевелятся. */
export function TypingDots({ who }: { who: string }) {
  return (
    <div className="flex items-center gap-2 px-1 py-1 text-xs text-neutral-text-secondary">
      <span className="flex gap-1">
        {[0, 1, 2].map((i) => (
          <span
            key={i}
            className="size-1.5 animate-bounce rounded-full bg-neutral-text-secondary/60"
            style={{ animationDelay: `${i * 140}ms`, animationDuration: "1s" }}
          />
        ))}
      </span>
      {who} печатает…
    </div>
  );
}

/* --------------------------------------------------------------- картинки */

/**
 * Полоса «нет связи» над лентой.
 *
 * Появляется с задержкой: короткий обрыв сокет переживает сам за секунду, и
 * плашка, мигающая на каждой смене вышки, тревожит сильнее, чем сам обрыв.
 * Тридцать секунд — это уже видимое молчание, и о нём честно сказать.
 */
const OFFLINE_NOTICE_DELAY_MS = 30_000;

export function ConnectionNotice({ state, reason }: { state: string; reason: string }) {
  const [show, setShow] = useState(false);

  useEffect(() => {
    if (state === "blocked") {
      setShow(true);
      return;
    }
    if (state === "online" || state === "connecting") {
      setShow(false);
      return;
    }
    const timer = setTimeout(() => setShow(true), OFFLINE_NOTICE_DELAY_MS);
    return () => clearTimeout(timer);
  }, [state]);

  if (!show) return null;
  const blocked = state === "blocked";
  return (
    <div
      role="status"
      className={`flex items-center gap-2 px-4 py-2 text-xs ${
        blocked ? "bg-error-bg text-error-text" : "bg-amber-50 text-amber-700"
      }`}
    >
      <Icon name={blocked ? "warning" : "cloud_off"} className="text-base" />
      {reason || "Нет связи с сервером. Новые сообщения могут приходить с задержкой."}
    </div>
  );
}
