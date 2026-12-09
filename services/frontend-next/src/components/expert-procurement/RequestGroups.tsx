"use client";

import { useState } from "react";

import { Icon } from "@/components/icons";
import { plural, pluralWord } from "@/lib/format";
import type { ProcurementThreadSummary, ProjectRequest } from "@/lib/procurement";
import { requestState } from "@/lib/procurement-logic";

/**
 * Заявки проекта группами (Project.dc.html): «Только что добавлены», «Требуют внимания»,
 * «Есть предложения», «Ждём предложений», «Выбрано», «Закрытые». Строка открывает заявку в
 * панели справа; что делать с заявкой, решается там.
 */

type Tone = "blue" | "warn" | "wait" | "fresh" | "done";

const TONE: Record<Tone, { dot: string; chip: string }> = {
  blue: { dot: "bg-[#0B63E5]", chip: "bg-[#EAF2FE] text-[#0B3F94]" },
  warn: { dot: "bg-[#E06A12]", chip: "bg-[#FFF3E6] text-[#8A3A08]" },
  wait: { dot: "bg-[#B5BAC6]", chip: "bg-[#F1F3F6] text-[#3A4050]" },
  fresh: { dot: "bg-[#2E9B5A]", chip: "bg-[#E5F5EA] text-[#17663A]" },
  done: { dot: "bg-[#2E9B5A]", chip: "bg-[#E5F5EA] text-[#17663A]" },
};

type GroupId = "added" | "attention" | "offers" | "waiting" | "chosen" | "closed";

const GROUP_TITLE: Record<GroupId, string> = {
  added: "Только что добавлены",
  attention: "Требуют внимания",
  offers: "Есть предложения",
  waiting: "Ждём предложений",
  chosen: "Выбрано",
  closed: "Закрытые",
};

const GROUP_ORDER: GroupId[] = ["added", "attention", "offers", "waiting", "chosen", "closed"];

/** Длинная группа показывает первые строки, остальные — по кнопке. */
const ROWS_SHOWN = 5;

export type RequestContext = {
  newIds: Set<number>;
  threads: Map<string, ProcurementThreadSummary>;
  justAdded: Set<number>;
};

export type RowInfo = {
  group: GroupId;
  tone: Tone;
  status: string;
  sub: string;
  unread: number;
  fresh: number;
};

/** Состояние строки заявки: группа, цвет, подпись. Одно место для списка, шапки и выбора по умолчанию. */
export function rowInfo(request: ProjectRequest, ctx: RequestContext): RowInfo {
  const state = requestState(request);
  const live = request.offers.filter((offer) => offer.status !== "rejected");
  const chosen = request.offers.filter((offer) => offer.status === "accepted");
  const fresh = live.filter(
    (offer) => offer.status === "sent" && (offer.is_new || ctx.newIds.has(offer.id)),
  ).length;
  let unread = 0;
  for (const thread of ctx.threads.values()) {
    if (thread.request_id === request.id) unread += thread.unread_count;
  }

  const category =
    state === "determining"
      ? "Подбираем категорию"
      : request.category_name ?? "Без категории";
  const sent =
    request.companies_count === null
      ? null
      : request.companies_count > 0
        ? `отправлена ${request.companies_count} ${pluralWord(request.companies_count, "компании", "компаниям", "компаниям")}`
        : "некому отправить";
  const sub = [category, sent].filter(Boolean).join(" · ");

  const closed = request.is_closed || Boolean(request.is_replaced);
  if (closed) {
    return {
      group: "closed",
      tone: chosen.length ? "done" : "wait",
      status: request.is_replaced ? "Разделена" : chosen.length ? "Выбрано" : "Закрыта",
      sub,
      unread,
      fresh: 0,
    };
  }
  if (ctx.justAdded.has(request.id)) {
    return { group: "added", tone: "fresh", status: "Отправляется", sub, unread, fresh };
  }
  if (fresh > 0) {
    return {
      group: "attention",
      tone: "blue",
      status: plural(fresh, "новое предложение", "новых предложения", "новых предложений"),
      sub,
      unread,
      fresh,
    };
  }
  if (unread > 0) {
    return {
      group: "attention",
      tone: "blue",
      status: live.length ? plural(live.length, "предложение", "предложения", "предложений") : "Вопрос компании",
      sub,
      unread,
      fresh,
    };
  }
  if (state === "need_category") {
    return { group: "attention", tone: "warn", status: "Нужна категория", sub, unread, fresh };
  }
  if (state === "ready" && request.companies_count === 0) {
    return { group: "attention", tone: "warn", status: "Нет компаний", sub, unread, fresh };
  }
  if (chosen.length) {
    return { group: "chosen", tone: "done", status: "Выбрано", sub, unread, fresh };
  }
  if (live.length) {
    return {
      group: "offers",
      tone: "blue",
      status: plural(live.length, "предложение", "предложения", "предложений"),
      sub,
      unread,
      fresh,
    };
  }
  return {
    group: "waiting",
    tone: "wait",
    status: state === "determining" ? "Подбираем категорию" : "Ждём предложений",
    sub,
    unread,
    fresh,
  };
}

/** Заявки, которые показываются: разделённая без предложений не нужна ни в одной группе. */
export function visibleRequests(requests: ProjectRequest[]): ProjectRequest[] {
  return requests.filter((request) => !request.is_replaced || request.offers.length > 0);
}

/** Какую заявку открыть, когда никакую ещё не выбрали: первую из самой срочной группы. */
export function firstRequest(requests: ProjectRequest[], ctx: RequestContext): ProjectRequest | null {
  const visible = visibleRequests(requests);
  for (const group of GROUP_ORDER) {
    const hit = visible.find((request) => rowInfo(request, ctx).group === group);
    if (hit) return hit;
  }
  return null;
}

export function RequestGroups({
  requests,
  ctx,
  selectedId,
  onSelect,
}: {
  requests: ProjectRequest[];
  ctx: RequestContext;
  selectedId: number | null;
  onSelect: (request: ProjectRequest) => void;
}) {
  const [expanded, setExpanded] = useState<Set<GroupId>>(() => new Set());
  const rows = visibleRequests(requests).map((request) => ({ request, info: rowInfo(request, ctx) }));

  return (
    <>
      {GROUP_ORDER.map((group) => {
        const items = rows.filter((row) => row.info.group === group);
        if (items.length === 0) return null;
        // Выбранная строка видна всегда, даже если она за пределами свёрнутой группы.
        const open = expanded.has(group) || items.length <= ROWS_SHOWN;
        const shown = open
          ? items
          : items.filter((row, index) => index < ROWS_SHOWN || row.request.id === selectedId);
        const hidden = items.length - shown.length;
        return (
          <section
            key={group}
            aria-label={GROUP_TITLE[group]}
            className="overflow-hidden rounded-[14px] border border-[#E6E8EE] bg-white"
          >
            <h3 className="border-b border-[#EEF0F3] bg-[#FAFBFC] px-4 py-3 text-xs font-semibold uppercase tracking-[0.04em] text-[#5E6577]">
              {GROUP_TITLE[group]} · {items.length}
            </h3>
            <ul className="m-0 list-none p-0">
              {shown.map(({ request, info }) => {
                const on = request.id === selectedId;
                const tone = TONE[info.tone];
                return (
                  <li key={request.id} className="border-b border-[#EEF0F3] last:border-b-0">
                    <button
                      type="button"
                      onClick={() => onSelect(request)}
                      aria-current={on ? "true" : undefined}
                      className={`flex w-full items-center gap-3 px-4 py-3.5 sm:gap-3.5 text-left transition-colors ${
                        group === "added" ? "proc-new" : ""
                      } ${
                        on
                          ? "bg-[#F5F8FF] shadow-[inset_3px_0_0_#0B63E5]"
                          : "bg-white md:hover:bg-[#FAFBFC]"
                      }`}
                    >
                      <span className={`size-2 shrink-0 rounded-full ${tone.dot}`} />
                      {/* Узко — статус под текстом, шире — справа: один и тот же чип, а не два. */}
                      <span className="flex min-w-0 flex-1 flex-col gap-1.5 sm:flex-row sm:items-center sm:gap-3">
                        <span className="min-w-0 flex-1">
                          <span className="line-clamp-2 text-[15px] font-semibold leading-snug text-[#141821] [overflow-wrap:anywhere] sm:line-clamp-1">
                            {request.text}
                          </span>
                          <span className="mt-0.5 block truncate text-[13px] text-[#5E6577]">{info.sub}</span>
                        </span>
                        <span className="flex min-w-0 flex-wrap items-center gap-1.5 sm:max-w-[45%] sm:shrink-0 sm:flex-nowrap">
                          {info.unread > 0 ? (
                            <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-[#EAF2FE] px-2 py-1 text-xs font-semibold text-[#0B3F94]">
                              <Icon name="chat" className="text-[13px]" />
                              {plural(info.unread, "новое", "новых", "новых")}
                            </span>
                          ) : null}
                          <span className={`min-w-0 truncate rounded-full px-2 py-1 text-xs font-semibold ${tone.chip}`}>
                            {info.status}
                          </span>
                        </span>
                      </span>
                      <Icon name="chevron_right" className="shrink-0 text-base text-[#9AA0AE]" />
                    </button>
                  </li>
                );
              })}
            </ul>
            {hidden > 0 ? (
              <button
                type="button"
                onClick={() => setExpanded((prev) => new Set(prev).add(group))}
                className="h-11 w-full border-t border-[#EEF0F3] bg-white text-[13px] font-semibold text-[#0B63E5] md:hover:bg-[#FAFBFC]"
              >
                Показать ещё {plural(hidden, "заявку", "заявки", "заявок")}
              </button>
            ) : null}
          </section>
        );
      })}
    </>
  );
}
