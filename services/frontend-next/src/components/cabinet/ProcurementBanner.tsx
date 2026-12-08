"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { Icon, type IconName } from "@/components/icons";
import { useSupportEvents } from "@/components/support/useSupportSocket";
import { motionMs } from "@/lib/motion";
import type { SupportEvent } from "@/lib/support-socket";

/**
 * Уведомления комплектации в правом нижнем углу кабинета, пока человек на сайте, но не
 * в разделе: «Новая заявка», «Новое предложение», «Новое сообщение», «Вас выбрали».
 *
 * Источник тот же, что у счётчика меню (`useProcurementUnread`): события `procurement.*`
 * сокета поддержки (`lib/support-socket.ts`). Матрица уведомлений их не касается: она решает
 * про письма и пуши, а это подсказка на открытом экране, как число у пункта меню.
 *
 * Внутри раздела карточек нет: экраны комплектации перечитывают себя по тем же сигналам.
 *
 * Карточка на род события, а не на событие: три новые заявки — одна карточка «Новые заявки ·
 * 3» со ссылкой в раздел, а не три. Выезжает справа налево, уезжает туда же; сама гаснет
 * через `AUTO_HIDE_MS`, пока на неё не навели и не поставили фокус. Свои действия не
 * объявляются: сообщения различаются по отправителю (`message_from_designer` /
 * `message_from_company`), а «предложение» приходит дизайнеру только от компаний.
 */

export type ProcurementAudience = "company" | "designer";

type Kind = "request" | "offer" | "offer_updated" | "message" | "won";

type Notice = { kind: Kind; requestId: number; offerId: number | null };

/** Сколько карточка стоит сама. Счётчик меню остаётся и после неё. */
const AUTO_HIDE_MS = 12_000;

const SECTION: Record<ProcurementAudience, string> = {
  company: "/procurement",
  designer: "/expert/procurement",
};

const COPY: Record<Kind, { one: string; many: string; hint: string; icon: IconName; action: string }> = {
  request: {
    one: "Новая заявка",
    many: "Новые заявки",
    hint: "Подходит вашим товарам",
    icon: "request_quote",
    action: "Посмотреть",
  },
  offer: {
    one: "Новое предложение",
    many: "Новые предложения",
    hint: "Компания прислала товары и цены",
    icon: "request_quote",
    action: "Открыть",
  },
  offer_updated: {
    one: "Предложение обновлено",
    many: "Предложения обновлены",
    hint: "Компания изменила условия",
    icon: "request_quote",
    action: "Открыть",
  },
  message: {
    one: "Новое сообщение",
    many: "Новые сообщения",
    hint: "Вам написали в обсуждении",
    icon: "chat",
    action: "Ответить",
  },
  won: {
    one: "Дизайнер выбрал ваше предложение",
    many: "Ваши предложения выбрали",
    hint: "Телефон дизайнера открыт",
    icon: "check",
    action: "Позвонить",
  },
};

/** Порядок карточек снизу вверх: самое важное у края экрана. */
const RANK: Kind[] = ["won", "message", "offer", "request", "offer_updated"];

type Effect = { add?: Notice; drop?: (notice: Notice) => boolean };

/** Событие сокета → что сделать со стопкой этой стороны. `null` — не про неё. */
export function noticeEffect(event: SupportEvent, audience: ProcurementAudience): Effect | null {
  const id = event.data.request_id;
  if (typeof id !== "number") return null;
  const rawOffer = event.data.offer_id;
  const offerId = typeof rawOffer === "number" ? rawOffer : null;
  if (event.event === "procurement.request.new") {
    return audience === "company" ? { add: { kind: "request", requestId: id, offerId: null } } : null;
  }
  if (event.event !== "procurement.request.changed") return null;
  const reason = event.data.reason;
  // Заявку закрыли или отменили: звать в неё больше незачем, ссылка вела бы в «не найдено».
  if (reason === "request_closed" || reason === "request_cancelled") {
    return { drop: (notice) => notice.requestId === id };
  }
  if (audience === "company") {
    if (reason === "message_from_designer") return { add: { kind: "message", requestId: id, offerId: null } };
    if (reason === "offer_accepted") return { add: { kind: "won", requestId: id, offerId: null } };
    // Дизайнер передумал в ту же минуту: «Вас выбрали» снимается, письма и пуша не будет.
    if (reason === "offer_unaccepted") return { drop: (notice) => notice.kind === "won" && notice.requestId === id };
    return null;
  }
  if (reason === "offer_sent") return { add: { kind: "offer", requestId: id, offerId } };
  if (reason === "offer_updated") return { add: { kind: "offer_updated", requestId: id, offerId } };
  if (reason === "message_from_company") return { add: { kind: "message", requestId: id, offerId: null } };
  if (reason === "offer_withdrawn") {
    return { drop: (notice) => notice.requestId === id && notice.kind !== "message" };
  }
  return null;
}

function requestHref(audience: ProcurementAudience, notice: Notice): string {
  if (audience === "company") return `/procurement/${notice.requestId}`;
  // У дизайнера адрес заявки уводит в её проект (`RequestRedirect`), `?offer=` едет дальше:
  // экран проекта докрутит до предложения и подсветит его.
  const offer = notice.offerId !== null ? `?offer=${notice.offerId}` : "";
  return `/expert/procurement/requests/${notice.requestId}${offer}`;
}

export function ProcurementBanner({ audience }: { audience: ProcurementAudience }) {
  const pathname = usePathname() ?? "";
  const section = SECTION[audience];
  const inside = pathname === section || pathname.startsWith(`${section}/`);
  const [notices, setNotices] = useState<Notice[]>([]);
  // Карточки, которые сейчас уезжают: остаются в разметке, пока не доедут.
  const [leaving, setLeaving] = useState<Set<Kind>>(() => new Set());
  const stackRef = useRef<HTMLDivElement>(null);

  const dismiss = useCallback((kind: Kind) => {
    setLeaving((prev) => new Set(prev).add(kind));
    window.setTimeout(() => {
      setNotices((prev) => prev.filter((notice) => notice.kind !== kind));
      setLeaving((prev) => {
        const next = new Set(prev);
        next.delete(kind);
        return next;
      });
    }, motionMs("base"));
  }, []);

  // Человек сам дошёл до раздела: там всё видно и без карточек.
  useEffect(() => {
    if (inside) setNotices([]);
  }, [inside]);

  useSupportEvents((event) => {
    if (inside) return;
    const effect = noticeEffect(event, audience);
    if (!effect) return;
    setNotices((prev) => {
      let next = effect.drop ? prev.filter((notice) => !effect.drop?.(notice)) : prev;
      if (effect.add) {
        const add = effect.add;
        next = [...next.filter((n) => !(n.kind === add.kind && n.requestId === add.requestId)), add];
      }
      return next;
    });
    // Пришло новое того же рода, пока карточка уезжала: она остаётся.
    if (effect.add) {
      const kind = effect.add.kind;
      setLeaving((prev) => {
        if (!prev.has(kind)) return prev;
        const next = new Set(prev);
        next.delete(kind);
        return next;
      });
    }
  });

  const kinds = RANK.filter((kind) => notices.some((notice) => notice.kind === kind));

  // Высота стопки — тостам кабинета: на широком экране они в том же углу и встают выше неё.
  useLayoutEffect(() => {
    const root = document.documentElement;
    const node = stackRef.current;
    if (!node || kinds.length === 0) {
      root.style.removeProperty("--corner-stack");
      return;
    }
    const observer = new ResizeObserver(() => {
      // Плюс зазор между стопкой и тостом — тот же `gap-2.5`, что между карточками.
      root.style.setProperty("--corner-stack", `${node.offsetHeight + 10}px`);
    });
    observer.observe(node);
    return () => {
      observer.disconnect();
      root.style.removeProperty("--corner-stack");
    };
  }, [kinds.length]);

  if (inside || kinds.length === 0) return null;

  return (
    <div
      ref={stackRef}
      aria-live="polite"
      className="pointer-events-none fixed right-4 bottom-[calc(var(--nav-bar-space)_+_var(--vv-bottom)_+_0.75rem)] left-4 z-[35] flex flex-col-reverse gap-2.5 md:right-6 md:bottom-6 md:left-auto md:w-[23rem]"
    >
      {kinds.map((kind) => {
        const same = notices.filter((notice) => notice.kind === kind);
        const latest = same[same.length - 1];
        return (
          <NoticeCard
            key={kind}
            kind={kind}
            count={same.length}
            // Несколько одного рода — в раздел: ссылка на одну из них соврала бы.
            href={same.length > 1 ? section : requestHref(audience, latest)}
            leaving={leaving.has(kind)}
            onDismiss={() => dismiss(kind)}
          />
        );
      })}
    </div>
  );
}

function NoticeCard({
  kind,
  count,
  href,
  leaving,
  onDismiss,
}: {
  kind: Kind;
  count: number;
  href: string;
  leaving: boolean;
  onDismiss: () => void;
}) {
  const copy = COPY[kind];
  const [paused, setPaused] = useState(false);
  const dismissRef = useRef(onDismiss);
  dismissRef.current = onDismiss;

  // Отсчёт заново на каждое новое событие того же рода (`count`) и после ухода курсора.
  useEffect(() => {
    if (paused || leaving) return;
    const timer = window.setTimeout(() => dismissRef.current(), AUTO_HIDE_MS);
    return () => window.clearTimeout(timer);
  }, [paused, leaving, count]);

  const title = count > 1 ? `${copy.many} · ${count}` : copy.one;
  const won = kind === "won";

  return (
    <div
      role="status"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      // Въезд — `@starting-style` (вариант `starting:`) справа на собственную ширину, выезд —
      // туда же классом. Длительности из шкалы: вход `base`, выход `fast`, как у тоста.
      className={`pointer-events-auto flex items-center gap-3 rounded-2xl border bg-white p-3 shadow-[0_16px_40px_rgba(16,24,40,0.18)] transition-[translate,opacity] ease-settle starting:translate-x-[calc(100%+1.5rem)] starting:opacity-0 ${
        won ? "border-[#A9D8B6]" : "border-[#C7DAF7]"
      } ${leaving ? "translate-x-[calc(100%+1.5rem)] opacity-0 duration-fast" : "translate-x-0 opacity-100 duration-base"}`}
    >
      <span
        className={`flex size-10 shrink-0 items-center justify-center rounded-full text-white ${
          won ? "bg-[#22A04B]" : "bg-[#0B63E5]"
        }`}
      >
        <Icon name={copy.icon} className="text-xl" />
      </span>
      <Link
        href={href}
        onClick={onDismiss}
        className="group/notice flex min-h-11 min-w-0 flex-1 flex-col justify-center rounded-lg"
      >
        <span className="text-sm font-bold leading-snug text-[#14171F] group-hover/notice:text-[#0B63E5]">
          {title}
        </span>
        <span className="text-xs leading-snug text-[#4B5563]">
          {count > 1 ? "Откройте раздел «Комплектация»" : copy.hint}
          <span className={`ml-1 font-bold ${won ? "text-[#17733A]" : "text-[#0B63E5]"}`}>
            {count > 1 ? "В раздел ›" : `${copy.action} ›`}
          </span>
        </span>
      </Link>
      <button
        type="button"
        onClick={onDismiss}
        aria-label="Скрыть уведомление"
        className="-mr-1 flex size-11 shrink-0 items-center justify-center rounded-lg text-[#6B7280] transition-colors hover:bg-[#F1F3F6] hover:text-[#14171F] md:size-9"
      >
        <Icon name="close" className="text-xl" />
      </button>
    </div>
  );
}
