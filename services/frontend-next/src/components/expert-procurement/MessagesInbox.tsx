"use client";

import { useState } from "react";

import { Icon } from "@/components/icons";
import { plural } from "@/lib/format";
import type { ProcurementThreadSummary, ProjectRequest } from "@/lib/procurement";

import { requestBadgeTone } from "./ui";

/** Ветка обсуждения вместе с тем, к какой заявке она относится. */
export type InboxThread = {
  thread: ProcurementThreadSummary;
  requestNum: number;
  requestText: string;
  closed: boolean;
};

/**
 * Сколько компаний видно сразу. Остальные — по кнопке и в области с прокруткой: одна
 * компания может завести по ветке на каждую заявку проекта, и список рос бы без конца.
 */
const COMPANIES_SHOWN = 4;

const TIME_FMT = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  hour: "2-digit",
  minute: "2-digit",
});
const DAY_FMT = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  day: "numeric",
  month: "short",
});

function whenLabel(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const sameDay = DAY_FMT.format(date) === DAY_FMT.format(new Date());
  return sameDay ? TIME_FMT.format(date) : DAY_FMT.format(date).replace(".", "");
}

/** Ветки проекта в порядке ящика: сначала непрочитанные, внутри — свежие сверху. */
export function inboxThreads(
  threads: Map<string, ProcurementThreadSummary>,
  requests: ProjectRequest[],
  projectOpen: boolean,
): InboxThread[] {
  const index = new Map(requests.map((request, i) => [request.id, { request, num: i + 1 }]));
  return [...threads.values()]
    .flatMap((thread) => {
      const hit = index.get(thread.request_id);
      if (!hit) return [];
      return [
        {
          thread,
          requestNum: hit.num,
          requestText: hit.request.text,
          closed: !projectOpen || hit.request.is_closed || Boolean(hit.request.is_replaced),
        },
      ];
    })
    .sort((a, b) => {
      const unread = Number(b.thread.unread_count > 0) - Number(a.thread.unread_count > 0);
      if (unread !== 0) return unread;
      return b.thread.last_message_at.localeCompare(a.thread.last_message_at);
    });
}

/** Ветки одной компании: строка ящика. */
type CompanyThreads = {
  companyId: number;
  companyName: string;
  logoUrl: string | null;
  items: InboxThread[];
  unread: number;
};

function byCompany(items: InboxThread[]): CompanyThreads[] {
  const groups = new Map<number, CompanyThreads>();
  // `items` уже в порядке ящика (непрочитанные, затем свежие), и группы наследуют его:
  // компания стоит там, где стоит её самая важная ветка.
  for (const item of items) {
    const { thread } = item;
    const group = groups.get(thread.company_id) ?? {
      companyId: thread.company_id,
      companyName: thread.company_name,
      logoUrl: thread.company_logo_url,
      items: [],
      unread: 0,
    };
    group.items.push(item);
    group.unread += thread.unread_count;
    groups.set(thread.company_id, group);
  }
  return [...groups.values()];
}

/**
 * Все переписки проекта в одном месте, строкой на компанию: последняя реплика, по скольким
 * заявкам идёт разговор и сколько непрочитанного. Компания с одной веткой открывает её
 * сразу; с несколькими — разворачивается списком своих веток, у каждой текст заявки.
 *
 * Модель остаётся «заявка × компания»: ответ всегда про конкретную заявку, и это видно в
 * каждой ветке. Высота ограничена: сразу видно `COMPANIES_SHOWN` компаний, остальные и
 * длинный список веток одной компании прокручиваются внутри блока, а не растягивают экран.
 */
export function MessagesInbox({
  items,
  activeKey,
  onOpen,
}: {
  items: InboxThread[];
  activeKey: string | null;
  onOpen: (item: InboxThread) => void;
}) {
  const [all, setAll] = useState(false);
  const [openCompany, setOpenCompany] = useState<number | null>(null);
  if (items.length === 0) return null;

  const companies = byCompany(items);
  const unreadMessages = companies.reduce((sum, group) => sum + group.unread, 0);
  const shown = all ? companies : companies.slice(0, COMPANIES_SHOWN);
  const hidden = companies.length - shown.length;

  return (
    <section
      aria-labelledby="procurement-inbox-title"
      className={`flex min-w-0 flex-col gap-2 rounded-[22px] border p-3 sm:p-4 ${
        unreadMessages > 0 ? "border-[#9FC3F7] bg-[#F2F7FE]" : "border-[#E4E7EC] bg-white"
      }`}
    >
      <header className="flex items-center justify-between gap-2 px-1">
        <h2
          id="procurement-inbox-title"
          className="flex items-center gap-2 text-[15px] font-extrabold text-[#14171F]"
        >
          <Icon name="chat" className="text-lg text-[#0B63E5]" />
          Сообщения компаний
        </h2>
        <span
          className={`text-xs font-bold ${
            unreadMessages > 0 ? "text-[#0B4FB8]" : "font-medium text-[#4B5563]"
          }`}
        >
          {unreadMessages > 0
            ? plural(unreadMessages, "новое", "новых", "новых")
            : plural(companies.length, "компания", "компании", "компаний")}
        </span>
      </header>

      <ul
        className={`m-0 flex list-none flex-col gap-1.5 p-0 ${
          all ? "custom-scrollbar max-h-[26rem] overflow-y-auto overscroll-contain pr-0.5" : ""
        }`}
      >
        {shown.map((group) => (
          <CompanyRow
            key={group.companyId}
            group={group}
            open={openCompany === group.companyId}
            activeKey={activeKey}
            onToggle={() => setOpenCompany((prev) => (prev === group.companyId ? null : group.companyId))}
            onOpen={onOpen}
          />
        ))}
      </ul>

      {hidden > 0 || all ? (
        <button
          type="button"
          onClick={() => setAll((value) => !value)}
          className="self-start rounded-[10px] px-2 py-1.5 text-[13px] font-bold text-[#0B63E5] hover:bg-[#EAF2FE]"
        >
          {all ? "Свернуть" : `Все компании · ${companies.length}`}
        </button>
      ) : null}
    </section>
  );
}

/**
 * Буква для аватара без логотипа: первая буква названия, а не организационной формы.
 * «ООО «Мебель»» давало «О» у половины компаний, и аватары переставали различаться.
 */
function companyInitial(name: string): string {
  const bare = name.replace(/^[^\p{L}\d]*(ООО|ОАО|ЗАО|ПАО|АО|ИП|OOO|LLC|LTD|Inc)(?![\p{L}\d])/iu, "");
  // Первая буква или цифра: кавычки, пробелы и невидимые символы в начале названия пропускаются.
  const letter = bare.match(/[\p{L}\d]/u)?.[0] ?? name.match(/[\p{L}\d]/u)?.[0] ?? "К";
  return letter.toUpperCase();
}

function CompanyAvatar({ group, fresh }: { group: CompanyThreads; fresh: boolean }) {
  return (
    <span
      className={`relative flex size-9 shrink-0 items-center justify-center rounded-full text-xs font-extrabold ${
        group.logoUrl ? "bg-white ring-1 ring-[#E4E7EC]" : requestBadgeTone(group.companyId)
      }`}
    >
      {group.logoUrl ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={group.logoUrl} alt="" loading="lazy" className="size-full rounded-full object-contain p-0.5" />
      ) : (
        companyInitial(group.companyName)
      )}
      {fresh ? (
        <span className="absolute -right-0.5 -top-0.5 size-3 rounded-full bg-[#0B63E5] ring-2 ring-white" />
      ) : null}
    </span>
  );
}

/**
 * Компания — одна карточка: шапка и, если веток несколько, сами ветки внутри той же рамки,
 * под чертой и по линии имени. Открытая в панели ветка отмечена заливкой, а не обводкой:
 * обводку обрезала прокрутка списка, и рамка выглядела сломанной.
 */
function CompanyRow({
  group,
  open,
  activeKey,
  onToggle,
  onOpen,
}: {
  group: CompanyThreads;
  open: boolean;
  activeKey: string | null;
  onToggle: () => void;
  onOpen: (item: InboxThread) => void;
}) {
  const latest = [...group.items].sort((a, b) =>
    b.thread.last_message_at.localeCompare(a.thread.last_message_at),
  )[0];
  const single = group.items.length === 1;
  const fresh = group.unread > 0;
  const keyOf = (item: InboxThread) => `${item.thread.request_id}:${item.thread.company_id}`;
  const activeHere = group.items.some((item) => keyOf(item) === activeKey);
  const expanded = !single && open;

  return (
    <li
      className={`overflow-hidden rounded-[14px] border transition-[background-color,border-color] duration-fast ease-out ${
        activeHere
          ? "border-[#9FC3F7] bg-white"
          : fresh
            ? "border-[#C7DAF7] bg-white"
            : expanded
              ? "border-[#E4E7EC] bg-white"
              : "border-transparent bg-[#F7F9FC]"
      }`}
    >
      <button
        type="button"
        onClick={single ? () => onOpen(group.items[0]) : onToggle}
        aria-expanded={single ? undefined : open}
        aria-current={single && activeHere ? "true" : undefined}
        className={`flex min-h-14 w-full min-w-0 items-center gap-3 px-3 py-2.5 text-left transition-colors duration-fast ease-out ${
          single && activeHere ? "bg-[#EAF2FE]" : "hover:bg-[#F3F6FA]"
        }`}
      >
        <CompanyAvatar group={group} fresh={fresh} />
        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="flex min-w-0 items-baseline gap-2">
            <span className={`truncate text-[13px] text-[#14171F] ${fresh ? "font-extrabold" : "font-bold"}`}>
              {group.companyName}
            </span>
            <span className="shrink-0 text-[11px] tabular-nums text-[#6B7280]">
              {whenLabel(latest.thread.last_message_at)}
            </span>
          </span>
          {single ? (
            <>
              <span className="truncate text-xs font-semibold text-[#4B5563]">{latest.requestText}</span>
              <MessagePreview item={latest} />
            </>
          ) : expanded ? (
            <span className="text-xs font-semibold text-[#4B5563]">
              {plural(group.items.length, "обсуждение", "обсуждения", "обсуждений")} по заявкам
            </span>
          ) : (
            <>
              <span className="text-xs font-semibold text-[#4B5563]">
                по {plural(group.items.length, "заявке", "заявкам", "заявкам")}
              </span>
              <MessagePreview item={latest} />
            </>
          )}
        </span>
        {fresh && !expanded ? <UnreadBadge count={group.unread} /> : null}
        {/* Одна ветка — стрелка «перейти», несколько — «развернуть»: та же стрелка, повёрнутая вниз. */}
        <Icon
          name="chevron_right"
          className={`shrink-0 text-lg text-[#9CA3AF] transition-[rotate] duration-base ease-settle ${
            single ? "" : open ? "-rotate-90" : "rotate-90"
          }`}
        />
      </button>

      {expanded ? (
        <ul className="custom-scrollbar m-0 max-h-72 list-none divide-y divide-[#EDF0F3] overflow-y-auto overscroll-contain border-t border-[#EDF0F3] p-0">
          {group.items.map((item) => {
            const active = keyOf(item) === activeKey;
            const unread = item.thread.unread_count;
            return (
              <li key={keyOf(item)}>
                <button
                  type="button"
                  onClick={() => onOpen(item)}
                  aria-current={active ? "true" : undefined}
                  // Отступ слева — по линии имени компании (аватар 36px + зазор 12px + поле 12px).
                  className={`flex min-h-12 w-full min-w-0 items-center gap-3 py-2.5 pl-[60px] pr-3 text-left transition-colors duration-fast ease-out ${
                    active ? "bg-[#EAF2FE]" : "hover:bg-[#F3F6FA]"
                  }`}
                >
                  <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="flex min-w-0 items-baseline gap-2">
                      <span
                        className={`truncate text-[13px] text-[#14171F] ${unread > 0 ? "font-bold" : "font-semibold"}`}
                      >
                        {item.requestText}
                      </span>
                      <span className="shrink-0 text-[11px] tabular-nums text-[#6B7280]">
                        {whenLabel(item.thread.last_message_at)}
                      </span>
                    </span>
                    <MessagePreview item={item} />
                  </span>
                  {unread > 0 ? <UnreadBadge count={unread} /> : null}
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </li>
  );
}

function MessagePreview({ item }: { item: InboxThread }) {
  const fresh = item.thread.unread_count > 0;
  return (
    <span className={`truncate text-[13px] ${fresh ? "font-semibold text-[#14171F]" : "text-[#4B5563]"}`}>
      {item.thread.last_sender_role === "designer" ? <span className="text-[#6B7280]">Вы: </span> : null}
      {item.thread.last_message_text}
    </span>
  );
}

function UnreadBadge({ count }: { count: number }) {
  return (
    <span className="inline-flex h-6 min-w-6 shrink-0 items-center justify-center rounded-full bg-[#0B63E5] px-1.5 text-xs font-bold tabular-nums text-white">
      {count}
    </span>
  );
}
