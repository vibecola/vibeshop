"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

import { oneOf, useUrlQuery } from "@/components/admin/useUrlQuery";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { tablistKeyDown } from "@/components/cabinet/tablist";
import { announceProcurementRead } from "@/components/cabinet/useProcurementUnread";
import { SearchField } from "@/components/expert-procurement/ui";
import { useProcurementSignals } from "@/components/expert-procurement/useProcurementSignals";
import { Icon, type IconName } from "@/components/icons";
import { FormSelect, type FormSelectOption } from "@/components/ui/FormSelect";
import { useToast } from "@/components/ui/Toast";
import { pluralWord } from "@/lib/format";
import {
  COMPANY_REQUESTS_PAGE_SIZE,
  loadCompanyRequest,
  loadCompanyRequests,
  loadCompanyRequestCategories,
  loadTabCounts,
  markAllCompanyRequestMessagesRead,
  type CompanyRequest,
  type CompanyRequestItem,
  type CompanySort,
  type CompanyTab,
  type CompanyTabCounts,
} from "@/lib/procurement-company";
import { telHref } from "@/lib/procurement-company-logic";
import { directionSource, loadDirections, type Direction } from "@/lib/procurement-directions";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Лента заявок в каталожных категориях компании. Фильтры сохраняются в адресе.
 */

const TABS = ["new", "mine", "won", "closed"] as const;
const SORTS = ["new", "deadline", "budget"] as const;
const SCROLL_STORAGE_KEY = "company-procurement:list-position";
const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-proc-accent";
const BUTTON = `inline-flex h-11 min-w-11 items-center justify-center gap-2 rounded-xl border border-proc-border bg-proc-card px-4 text-sm font-semibold text-proc-ink transition-colors hover:bg-proc-neutral active:bg-proc-tint disabled:opacity-60 ${FOCUS}`;
const LINK_BUTTON = `inline-flex min-h-11 items-center text-[13px] font-semibold text-proc-accent hover:underline active:opacity-75 disabled:opacity-60 ${FOCUS}`;
const FILTER = `h-11 max-h-11 rounded-xl border-proc-border bg-proc-card text-proc-ink ${FOCUS}`;

const TAB_LABEL: Record<CompanyTab, string> = {
  new: "Новые",
  mine: "Мои ответы",
  won: "Выбрали нас",
  closed: "Закрытые",
};

const SORT_OPTIONS: FormSelectOption<CompanySort>[] = [
  { value: "new", title: "По активности" },
  { value: "deadline", title: "Ближайший срок" },
  { value: "budget", title: "По убыванию бюджета" },
];

const EMPTY_TITLE: Record<CompanyTab, string> = {
  new: "Новых заявок нет",
  mine: "У вас пока нет предложений",
  won: "Вас пока не выбирали",
  closed: "Закрытых заявок нет",
};

const EMPTY_DESCRIPTION: Record<CompanyTab, string> = {
  new: "Заявки появятся, когда дизайнерам понадобятся товары из ваших категорий.",
  mine: "Здесь появятся заявки, на которые вы отправите предложение.",
  won: "Здесь появятся заявки, в которых дизайнер выбрал ваше предложение.",
  closed: "Здесь будут завершённые и отменённые заявки, их обсуждения и ваши предложения.",
};

function needsAttention(item: CompanyRequestItem) {
  return (item.needs_attention ?? item.is_unread) || (item.unread_messages_count ?? 0) > 0;
}

type Query = { tab: CompanyTab; q: string; sort: CompanySort; category: string };
type ListPosition = { href: string; top: number; pages: number };

const CODEC = {
  parse: (params: URLSearchParams): Query => ({
    tab: oneOf(params, "tab", TABS),
    q: params.get("q") ?? "",
    sort: oneOf(params, "sort", SORTS),
    category: /^[1-9]\d{0,9}$/.test(params.get("category") ?? "") ? params.get("category")! : "",
  }),
  serialize: (query: Query) => ({
    tab: query.tab === "new" ? null : query.tab,
    q: query.q,
    sort: query.sort === "new" ? null : query.sort,
    category: query.category,
  }),
};

function takeListPosition(href: string): ListPosition | null {
  try {
    const saved = sessionStorage.getItem(SCROLL_STORAGE_KEY);
    if (!saved) return null;
    sessionStorage.removeItem(SCROLL_STORAGE_KEY);
    const position: ListPosition = JSON.parse(saved);
    return position.href === href && Number.isFinite(position.top) && Number.isInteger(position.pages) && position.pages > 0
      ? position
      : null;
  } catch {
    return null;
  }
}

export function RequestsClient() {
  const [query, setQuery] = useUrlQuery(CODEC);
  const pathname = usePathname();
  const params = useSearchParams().toString();
  const returnTo = params ? `${pathname}?${params}` : pathname;
  const [text, setText] = useState(query.q);
  const [items, setItems] = useState<CompanyRequestItem[] | null>(null);
  // Для какого отбора пришёл `items`. Пока ответ на новый отбор не пришёл, старый
  // список рисуется со своей вкладкой, а пустой не показывается вовсе: иначе
  // «Новые», где ничего нет, на миг читались как пустые «Выбрали нас».
  const [loaded, setLoaded] = useState<Query | null>(null);
  const [categoryOptions, setCategoryOptions] = useState<{ id: number; name: string }[]>([]);
  const [total, setTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [dim, setDim] = useState(false);
  const [more, setMore] = useState<"idle" | "loading" | "failed">("idle");
  const [tabCounts, setTabCounts] = useState<CompanyTabCounts | null>(null);
  const [marking, setMarking] = useState(false);
  const [contact, setContact] = useState<number | null>(null);
  const toast = useToast();
  const listRef = useRef<HTMLDivElement>(null);
  const initialUrl = useRef(returnTo);
  const restore = useRef<ListPosition | null>(null);
  const positionRead = useRef(false);
  const listRun = useRef(0);
  // Сколько строк уже показано: сигнал сокета перечитывает их все, а не одну
  // первую страницу, иначе дочитанный хвост пропадал бы из-под пальца.
  const shown = useRef(0);
  shown.current = items?.length ?? 0;

  const { tab, q, sort, category } = query;

  useEffect(() => {
    let active = true;
    loadCompanyRequestCategories(tab, q).then((options) => {
      if (active) setCategoryOptions(options);
    }).catch(() => {
      if (active) setCategoryOptions([]);
    });
    return () => { active = false; };
  }, [tab, q]);

  const load = useCallback(
    /** `quiet` — перечитывание по сигналу сокета: список не гаснет, строки меняются на месте. */
    async (keep: boolean, quiet = false, restoredPages = 1) => {
      const run = ++listRun.current;
      if (!quiet) setDim(true);
      try {
        const pages = keep ? Math.max(1, Math.ceil(shown.current / COMPANY_REQUESTS_PAGE_SIZE)) : restoredPages;
        const results = await Promise.all(
          Array.from({ length: pages }, (_, index) =>
            loadCompanyRequests({ tab, q, sort, category, offset: index * COMPANY_REQUESTS_PAGE_SIZE }),
          ),
        );
        if (run !== listRun.current) return;
        setItems(results.flatMap((page) => page.items));
        setLoaded({ tab, q, sort, category });
        setTotal(results[results.length - 1].total);
        setMore("idle");
        setError(null);
      } catch (failure) {
        if (run === listRun.current && !quiet) setError((failure as Error).message);
      } finally {
        if (run === listRun.current) setDim(false);
      }
    },
    [tab, q, sort, category],
  );

  const countsRun = useRef(0);
  const refreshTabCounts = useCallback(() => {
    const run = ++countsRun.current;
    loadTabCounts()
      .then((counts) => {
        if (run === countsRun.current) setTabCounts(counts);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!positionRead.current) {
      positionRead.current = true;
      restore.current = takeListPosition(initialUrl.current);
    }
    void load(false, false, restore.current?.pages);
  }, [load]);

  useLayoutEffect(() => {
    if (!items || !restore.current) return;
    const main = listRef.current?.closest("main");
    main?.scrollTo({ top: restore.current.top, behavior: "instant" });
    restore.current = null;
  }, [items]);

  useEffect(() => {
    refreshTabCounts();
    window.addEventListener("focus", refreshTabCounts);
    const interval = window.setInterval(refreshTabCounts, 60_000);
    return () => {
      window.removeEventListener("focus", refreshTabCounts);
      window.clearInterval(interval);
    };
  }, [refreshTabCounts]);

  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery((prev) => (prev.q === text.trim() ? prev : { ...prev, q: text.trim() }));
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [text, setQuery]);

  // Сигнал — не действие человека: список не приглушается. Раньше каждое сообщение
  // дизайнера на миг делало всю ленту серой.
  useProcurementSignals(() => {
    void load(true, true);
    refreshTabCounts();
  });

  const activeLoad = useRef(load);
  activeLoad.current = load;

  async function markAllRead() {
    if (marking) return;
    setMarking(true);
    try {
      await markAllCompanyRequestMessagesRead();
      setItems((prev) => prev?.map((item) => ({
        ...item,
        unread_messages_count: 0,
      })) ?? null);
      setTabCounts((prev) => prev ? {
        ...prev,
        unread_message: undefined,
        unread_chats: { new: 0, mine: 0, won: 0, closed: 0 },
        unread_chat_count: 0,
      } : null);
      announceProcurementRead();
      toast("Все сообщения в заявках прочитаны", "success");
      void activeLoad.current(true, true);
      refreshTabCounts();
    } catch (failure) {
      toast((failure as Error).message, "error");
    } finally {
      setMarking(false);
    }
  }

  function rememberPosition() {
    try {
      const top = listRef.current?.closest("main")?.scrollTop ?? 0;
      const pages = Math.max(1, Math.ceil(shown.current / COMPANY_REQUESTS_PAGE_SIZE));
      sessionStorage.setItem(SCROLL_STORAGE_KEY, JSON.stringify({ href: returnTo, top, pages }));
    } catch {
      // Навигация работает и при недоступном sessionStorage.
    }
  }

  async function showMore() {
    if (!items) return;
    const run = listRun.current;
    setMore("loading");
    try {
      const page = await loadCompanyRequests({ tab, q, sort, category, offset: items.length });
      if (run !== listRun.current) return;
      setItems((prev) => {
        const known = new Set((prev ?? []).map((item) => item.id));
        return [...(prev ?? []), ...page.items.filter((item) => !known.has(item.id))];
      });
      setTotal(page.total);
      setMore("idle");
    } catch {
      if (run === listRun.current) setMore("failed");
    }
  }

  const stale = loaded !== null && (loaded.tab !== tab || loaded.q !== q || loaded.sort !== sort || loaded.category !== category);
  const message = tabCounts?.unread_message;
  const shownTab = loaded?.tab ?? tab;
  const filtered = Boolean(loaded?.q || query.category);
  const categories = new Map(categoryOptions.map(({ id, name }) => [String(id), name]));
  for (const item of items ?? []) {
    if (item.category_name) categories.set(String(item.category_id), item.category_name);
  }
  const visibleItems = loaded?.category ? items?.filter((item) => String(item.category_id) === loaded.category) : items;
  const attention = visibleItems?.filter(needsAttention) ?? [];
  const other = visibleItems?.filter((item) => !needsAttention(item)) ?? [];
  const canShowMore = Boolean(items && items.length < total && !stale);
  const hasUnreadChats = tabCounts?.unread_chats
    ? Object.values(tabCounts.unread_chats).some((count) => count > 0)
    : Boolean(message || items?.some((item) => (item.unread_messages_count ?? 0) > 0));

  return (
    <div ref={listRef} className="flex-1 bg-proc-page px-4 pb-8 pt-5 text-proc-ink min-[760px]:px-10 min-[760px]:pb-12 min-[760px]:pt-8">
      <div className="mx-auto max-w-page min-w-0">
        <header>
          <h1 className="text-[30px] font-bold leading-[1.15] tracking-[-0.02em]">
            Заявки от дизайнеров
          </h1>
          <p className="mt-2 text-[15px] leading-5 text-proc-muted">
            Подобраны по вашим товарам и направлениям.
          </p>
        </header>

        <DirectionsBar />

        <div
          role="tablist"
          aria-label="Заявки"
          onKeyDown={tablistKeyDown}
          className="mt-6 flex flex-wrap gap-x-4 border-b border-proc-border sm:gap-x-7"
        >
          {TABS.map((value) => {
            const on = tab === value;
            const count = tabCounts?.[value] ?? (value === shownTab && !filtered ? total : null);
            const unread = tabCounts?.unread_chats?.[value] ??
              (value === shownTab ? (items ?? []).filter((item) => (item.unread_messages_count ?? 0) > 0).length : 0);
            return (
              <button
                key={value}
                id={`requests-tab-${value}`}
                type="button"
                role="tab"
                aria-selected={on}
                aria-controls="requests-panel"
                tabIndex={on ? 0 : -1}
                onClick={() => setQuery((prev) => ({ ...prev, tab: value }))}
                className={`-mb-px flex h-11 items-center gap-2 whitespace-nowrap border-b-2 text-sm transition-colors active:text-proc-accent ${FOCUS} ${
                  on
                    ? "border-proc-accent font-bold text-proc-accent"
                    : "border-transparent font-medium text-proc-secondary hover:text-proc-ink"
                }`}
              >
                {TAB_LABEL[value]}
                {count !== null ? (
                  <span className={`font-medium tabular-nums ${on ? "text-inherit" : "text-proc-muted"}`}>
                    {count}
                  </span>
                ) : null}
                {unread > 0 ? (
                  <span className="size-2 rounded-full bg-proc-accent">
                    <span className="sr-only">Чатов с новыми сообщениями: {unread}</span>
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>

        <div className="mt-5 grid grid-cols-2 gap-3 sm:flex">
          <SearchField
            value={text}
            onChange={(value) => setText(value.slice(0, 100))}
            label="Поиск по заявкам"
            placeholder="Поиск по заявкам и именам дизайнеров…"
            className="col-span-full min-w-0 flex-1 [&_input]:rounded-xl [&_input]:border [&_input]:border-proc-border [&_input]:bg-proc-card [&_input]:focus:ring-proc-accent [&_input]:focus:ring-offset-2"
          />
          <div className="min-w-0 sm:w-44 sm:shrink-0">
            <FormSelect
              value={query.category}
              options={[
                { value: "", title: "Все категории" },
                ...Array.from(categories, ([value, title]) => ({ value, title })),
              ]}
              onChange={(value) => setQuery((prev) => ({ ...prev, category: value }))}
              ariaLabel="Категория заявок"
              placeholder="Выбранная категория"
              className={FILTER}
              searchable={categories.size >= 15}
            />
          </div>
          <div className="min-w-0 sm:w-52 sm:shrink-0">
            <FormSelect
              value={sort}
              options={SORT_OPTIONS}
              onChange={(value) => setQuery((prev) => ({ ...prev, sort: value }))}
              ariaLabel="Порядок заявок"
              className={FILTER}
            />
          </div>
        </div>

        <div
          id="requests-panel"
          role="tabpanel"
          aria-labelledby={`requests-tab-${tab}`}
          aria-busy={dim || stale}
          className={`mt-7 transition-opacity ${dim && items?.length ? "opacity-60" : ""}`}
        >
          {error ? (
            <ListState icon="cloud_off" title="Не удалось загрузить заявки" text={error}>
              <button type="button" disabled={dim} className={BUTTON} onClick={() => void load(!stale)}>
                {dim ? "Загрузка…" : "Повторить"}
              </button>
            </ListState>
          ) : !items || (stale && items.length === 0) ? (
            <ListSkeleton />
          ) : visibleItems?.length === 0 && !stale ? (
            filtered ? (
              <ListState
                icon="search"
                title={q ? `Ничего не нашлось по запросу «${q}»` : "В этой категории нет заявок"}
              >
                <button
                  type="button"
                  className={LINK_BUTTON}
                  onClick={() => {
                    setText("");
                    setQuery((prev) => ({ ...prev, q: "", category: "" }));
                  }}
                >
                  Сбросить фильтры
                </button>
              </ListState>
            ) : (
              <ListState icon="description" title={EMPTY_TITLE[shownTab]} text={EMPTY_DESCRIPTION[shownTab]}>
                {shownTab !== "new" && shownTab !== "closed" ? (
                  <button
                    type="button"
                    className={LINK_BUTTON}
                    onClick={() => setQuery((prev) => ({ ...prev, tab: "new" }))}
                  >
                    Посмотреть новые заявки
                  </button>
                ) : null}
              </ListState>
            )
          ) : (
            <div className="flex flex-col gap-7">
              <RequestGroup
                title="Нужно ваше внимание"
                items={attention}
                message={message}
                returnTo={returnTo}
                rememberPosition={rememberPosition}
                onContact={setContact}
                showCaughtUp
                markAll={hasUnreadChats ? () => void markAllRead() : undefined}
                marking={marking}
              />
              <RequestGroup
                title={shownTab === "mine" ? "Ждём ответа дизайнеров" : shownTab === "new" ? "Просмотренные заявки" : "Остальные заявки"}
                items={other}
                message={message}
                returnTo={returnTo}
                rememberPosition={rememberPosition}
                onContact={setContact}
              />
            </div>
          )}

          {!error && canShowMore ? (
            <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
              <p className="text-[13px] text-proc-muted">
                Показано {items?.length} из {total} {pluralWord(total, "заявки", "заявок", "заявок")}
              </p>
              {more === "failed" ? (
                <p role="alert" className="text-[13px] text-proc-error">Не удалось загрузить остальные заявки.</p>
              ) : null}
              <button
                type="button"
                onClick={() => void showMore()}
                disabled={more === "loading"}
                className={BUTTON}
              >
                {more === "loading" ? (
                  <Icon name="progress_activity" className="animate-spin text-lg" />
                ) : null}
                {more === "failed" ? "Повторить" : `Показать ещё ${COMPANY_REQUESTS_PAGE_SIZE}`}
              </button>
            </div>
          ) : null}
        </div>
      </div>
      {contact !== null ? <RequestContact requestId={contact} onClose={() => setContact(null)} /> : null}
    </div>
  );
}

function ListState({
  icon,
  title,
  text,
  children,
}: {
  icon: IconName;
  title: string;
  text?: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-[14px] border border-proc-border bg-proc-card px-6 py-14 text-center">
      <span className="flex size-[52px] items-center justify-center rounded-full bg-proc-neutral text-proc-muted">
        <Icon name={icon} className="text-2xl" />
      </span>
      <h2 className="mt-2 max-w-full break-words text-[17px] font-bold [overflow-wrap:anywhere]">{title}</h2>
      {text ? <p className="max-w-[360px] text-sm leading-5 text-proc-muted">{text}</p> : null}
      {children}
    </div>
  );
}

function ListSkeleton() {
  return (
    <div role="status" aria-label="Загружаем заявки" className="divide-y divide-proc-divider overflow-hidden rounded-[14px] border border-proc-border bg-proc-card">
      {Array.from({ length: 5 }, (_, index) => (
        <div key={index} aria-hidden="true" className="flex min-h-[76px] items-center gap-4 px-5 py-4 motion-safe:animate-pulse">
          <div className="size-11 shrink-0 rounded-full bg-proc-neutral" />
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            <div className="h-4 w-3/4 max-w-52 rounded bg-proc-neutral" />
            <div className="h-3 w-1/2 max-w-36 rounded bg-proc-neutral" />
          </div>
        </div>
      ))}
    </div>
  );
}

const ACTIVITY_DATE = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "short",
  timeZone: "Europe/Moscow",
});

function activityLabel(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : ACTIVITY_DATE.format(date).replace(".", "");
}

type RowActions = {
  returnTo: string;
  rememberPosition: () => void;
  onContact: (requestId: number) => void;
};

function RequestGroup({
  title,
  items,
  message,
  showCaughtUp = false,
  markAll,
  marking = false,
  ...actions
}: RowActions & {
  title: string;
  items: CompanyRequestItem[];
  message: CompanyTabCounts["unread_message"];
  showCaughtUp?: boolean;
  markAll?: () => void;
  marking?: boolean;
}) {
  if (items.length === 0 && !showCaughtUp) return null;

  return (
    <section>
      <div className="mb-3 flex min-w-0 flex-wrap items-center justify-between gap-x-3">
        <h2 className="flex items-center gap-2 text-[15px] font-bold">
          {title}
          <span className="rounded-[10px] bg-proc-neutral px-2 py-0.5 text-xs font-semibold tabular-nums text-proc-secondary">
            {items.length}
          </span>
        </h2>
        {markAll ? (
          <button type="button" disabled={marking} onClick={markAll} className={`-my-2 ${LINK_BUTTON}`}>
            Отметить всё прочитанным
          </button>
        ) : null}
      </div>
      {items.length === 0 ? (
        <div role="status" className="flex items-center gap-3.5 rounded-[14px] border border-proc-border bg-proc-card px-4 py-[18px] sm:px-5">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-proc-success text-proc-success-ink">
            <Icon name="check" className="text-lg" />
          </span>
          <div className="min-w-0">
            <p className="text-[15px] font-semibold">Сейчас ничего не требует внимания</p>
            <p className="mt-0.5 text-[13px] leading-5 text-proc-muted">
              Здесь появятся новые сообщения и решения дизайнеров.
            </p>
          </div>
        </div>
      ) : (
        <ul className="m-0 list-none divide-y divide-proc-divider overflow-hidden rounded-[14px] border border-proc-border p-0">
          {items.map((item) => (
            <li key={item.id}>
              <RequestRow item={item} message={message?.request_id === item.id ? message : undefined} {...actions} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function RequestRow({
  item,
  message,
  returnTo,
  rememberPosition,
  onContact,
}: RowActions & {
  item: CompanyRequestItem;
  message: CompanyTabCounts["unread_message"];
}) {
  const [brokenAvatar, setBrokenAvatar] = useState<string | null>(null);
  const unread = needsAttention(item);
  const unreadMessages = item.unread_messages_count ?? 0;
  const won = item.outcome === "won";
  const sent = item.my_offer_status === "sent";
  const activity = item.last_activity_at ?? item.created_at;
  const date = activityLabel(activity);
  const designer = item.designer_name ?? message?.designer;
  const avatar = item.designer_avatar_url;
  const initials = designer?.trim().split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
  const preview = item.last_message_preview?.trim() || message?.text?.trim();
  const meta = [
    designer,
    item.category_name,
    item.files_count > 0
      ? `${item.files_count} ${pluralWord(item.files_count, "файл", "файла", "файлов")}`
      : null,
    item.offers_count
      ? `${item.offers_count} ${pluralWord(item.offers_count, "отклик", "отклика", "откликов")}`
      : null,
  ].filter(Boolean).join(" · ");

  const detailQuery = new URLSearchParams({ returnTo });
  if (unreadMessages > 0) detailQuery.set("chat", "1");

  return (
    <div className={`group relative flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-4 transition-colors min-[760px]:flex-nowrap min-[760px]:gap-x-4 min-[760px]:px-5 ${
      unread ? "bg-proc-unread hover:bg-proc-tint" : "bg-proc-card hover:bg-proc-page"
    }`}>
      <span className="relative flex size-11 shrink-0 items-center justify-center rounded-full bg-proc-neutral text-sm font-semibold text-proc-secondary">
        {avatar && avatar !== brokenAvatar ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={avatar}
            alt=""
            loading="lazy"
            className="size-full rounded-full object-cover"
            onError={() => setBrokenAvatar(avatar)}
          />
        ) : (
          <span aria-hidden="true">{initials || <Icon name="person" className="text-xl" />}</span>
        )}
        {unreadMessages > 0 ? (
          <span className="absolute -right-[7px] -top-[5px] inline-flex h-5 min-w-5 items-center justify-center rounded-full border-2 border-proc-card bg-proc-accent px-1 text-[11px] font-bold tabular-nums text-white">
            <span className="sr-only">Непрочитанных сообщений: {unreadMessages}</span>
            <span aria-hidden="true">{unreadMessages > 99 ? "99+" : unreadMessages}</span>
          </span>
        ) : unread ? (
          <span className="absolute right-0 top-0 size-3 rounded-full border-2 border-proc-card bg-proc-accent">
            <span className="sr-only">Требует внимания</span>
          </span>
        ) : null}
      </span>

      <Link
        prefetch={false}
        href={`/procurement/${item.id}?${detailQuery}`}
        onNavigate={rememberPosition}
        className="flex min-h-11 min-w-0 flex-1 basis-[calc(100%-56px)] flex-col justify-center gap-1 after:absolute after:inset-0 active:text-proc-accent focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-proc-accent focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-proc-accent min-[760px]:basis-auto"
      >
        <span className={`truncate text-[15px] leading-5 ${unread ? "font-bold" : "font-medium"}`}>
          {item.title || item.text}
          {unreadMessages > 0 ? (
            <span className="sr-only">, непрочитанных сообщений: {unreadMessages}</span>
          ) : null}
        </span>
        {meta ? <span className="truncate text-[13px] leading-[18px] text-proc-muted">{meta}</span> : null}
        {item.match && !unreadMessages ? <MatchReason match={item.match} /> : null}
        {unreadMessages > 0 ? (
          <span className="truncate text-[13px] leading-[18px] text-proc-ink">
            {preview || (message ? "Вложение" : "Новое сообщение от дизайнера")}
          </span>
        ) : null}
      </Link>

      <div className="ml-14 flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 min-[760px]:ml-0 min-[760px]:flex-col min-[760px]:items-end min-[760px]:gap-1.5">
        {won ? (
          <span className="rounded-xl bg-proc-success px-2.5 py-[3px] text-xs font-semibold text-proc-success-ink">
            Дизайнер выбрал вас
          </span>
        ) : sent ? (
          <span className="rounded-xl bg-proc-neutral px-2.5 py-[3px] text-xs font-semibold text-proc-secondary">
            Предложение отправлено
          </span>
        ) : null}
        {date ? <time dateTime={activity} className="whitespace-nowrap text-xs tabular-nums text-proc-muted">{date}</time> : null}
      </div>

      {won ? (
        <button
          type="button"
          className={`relative z-10 ml-auto inline-flex h-11 items-center rounded-[10px] bg-proc-accent px-4 text-[13px] font-semibold text-white hover:brightness-95 active:brightness-90 min-[760px]:ml-0 ${FOCUS}`}
          onClick={() => onContact(item.id)}
        >
          Связаться
        </button>
      ) : (
        <Icon name="chevron_right" className="hidden shrink-0 text-xl text-proc-muted min-[760px]:inline-block" />
      )}
    </div>
  );
}

/** «Ваши направления:» над вкладками (CompanyFeed.dc.html). Без направлений — приглашение их описать. */
/** Сколько направлений видно сразу: двадцать длинных названий съели бы экран над заявками. */
const DIRECTIONS_SHOWN = 5;

function DirectionsBar() {
  const [directions, setDirections] = useState<Direction[] | null>(null);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    let active = true;
    loadDirections().then(
      (state) => { if (active) setDirections(state.directions); },
      () => { if (active) setDirections(null); },
    );
    return () => { active = false; };
  }, []);

  if (directions === null) return null;
  if (directions.length === 0) {
    return (
      <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-[14px] border border-proc-border bg-proc-card px-4 py-3.5">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-proc-tint text-proc-accent">
          <Icon name="star_shine" className="text-lg" />
        </span>
        <p className="min-w-0 flex-1 basis-56 text-sm leading-5 text-proc-secondary">
          <b className="block text-proc-ink">Заявки придут и без каталога</b>
          Опишите своими словами, что вы можете предложить.
        </p>
        <Link prefetch={false} href="/procurement/directions" className={LINK_BUTTON}>
          Описать направления
        </Link>
      </div>
    );
  }
  const hidden = expanded ? 0 : Math.max(0, directions.length - DIRECTIONS_SHOWN);
  const shown = hidden ? directions.slice(0, DIRECTIONS_SHOWN) : directions;
  return (
    <div className="mt-5 flex flex-wrap items-center gap-2 rounded-[14px] border border-proc-border bg-proc-card px-4 py-2.5">
      <span className="mr-1 text-[13px] font-semibold text-proc-muted">Ваши направления:</span>
      {shown.map((direction) => (
        <span
          key={direction.title}
          title={direction.title}
          className={`max-w-full truncate rounded-full px-[11px] py-[5px] text-[13px] sm:max-w-[260px] ${
            directionSource(direction).tone === "catalog"
              ? "bg-proc-success text-proc-success-ink"
              : "bg-proc-tint text-[#183F99]"
          }`}
        >
          {direction.title}
        </span>
      ))}
      {hidden || directions.length > DIRECTIONS_SHOWN ? (
        <button
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded((value) => !value)}
          className={`inline-flex min-h-11 items-center px-1 text-[13px] font-semibold text-proc-muted hover:text-proc-ink ${FOCUS}`}
        >
          {hidden ? `ещё ${hidden}` : "Свернуть"}
        </button>
      ) : null}
      <Link prefetch={false} href="/procurement/directions" className={`ml-auto ${LINK_BUTTON}`}>
        Изменить
      </Link>
    </div>
  );
}

function MatchReason({ match }: { match: NonNullable<CompanyRequestItem["match"]> }) {
  const catalog = match.kind === "catalog";
  const note = catalog
    ? match.catalog_products
      ? `у вас ${match.catalog_products} ${pluralWord(match.catalog_products, "товар", "товара", "товаров")} в этой категории`
      : null
    : match.direction
      ? `вы указали «${match.direction}»`
      : null;
  return (
    <span className="mt-0.5 flex min-w-0 items-center gap-1.5 text-xs">
      <span
        className={`shrink-0 rounded-[10px] px-2 py-[3px] font-semibold ${
          catalog ? "bg-proc-success text-proc-success-ink" : "bg-proc-tint text-[#183F99]"
        }`}
      >
        {catalog ? "Из каталога" : "По описанию"}
      </span>
      {note ? <span className="truncate text-proc-muted">{note}</span> : null}
    </span>
  );
}

function RequestContact({ requestId, onClose }: { requestId: number; onClose: () => void }) {
  const [request, setRequest] = useState<CompanyRequest | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    loadCompanyRequest(requestId).then(
      (result) => { if (!cancelled) setRequest(result); },
      () => { if (!cancelled) setError(true); },
    );
    return () => { cancelled = true; };
  }, [requestId, attempt]);

  const phone = request?.outcome === "won" && request.my_offer?.status === "accepted"
    ? request.contact.phone
    : null;

  return (
    <BottomSheet open onClose={onClose} title="Контакт дизайнера">
      {error ? (
        <div className="space-y-3">
          <p role="alert" className="text-sm text-proc-error">Не удалось загрузить контакт.</p>
          <button type="button" className={BUTTON} onClick={() => {
            setError(false);
            setAttempt((previous) => previous + 1);
          }}>
            Повторить
          </button>
        </div>
      ) : request ? (
        <div className="flex flex-col items-start gap-2">
          <p className="break-words font-semibold [overflow-wrap:anywhere]">
            {request.contact.name ?? request.specialist.full_name}
          </p>
          {phone ? (
            <a href={telHref(phone)} className={BUTTON}>
              <Icon name="call" className="text-lg" />
              {phone}
            </a>
          ) : <p className="text-sm text-proc-muted">Телефон недоступен.</p>}
        </div>
      ) : (
        <p role="status" className="text-sm text-proc-muted">Загружаем контакт…</p>
      )}
    </BottomSheet>
  );
}
