"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { AdminEmpty, AdminError, AdminSkeleton } from "@/components/admin/States";
import { oneOf, pageParam, useUrlQuery } from "@/components/admin/useUrlQuery";
import { Pagination } from "@/components/cabinet/Pagination";
import { Lightbox } from "@/components/expert-projects/editor/Lightbox";
import { Icon, type IconName } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import {
  AVATAR_COLORS,
  MAX_GRANT_RUB,
  PAGE_SIZE,
  PERIODS,
  PROVIDER_LABELS,
  accountTitle,
  fetchAppUser,
  fetchAppUsers,
  grantBalance,
  initials,
  newRequestKey,
  seconds,
  type AppUserCard,
  type AppUserJob,
  type AppUserList,
  type AppUserListItem,
  type AppUserTransaction,
  type Period,
  type Provider,
} from "@/lib/admin-app-users";
import { dayLabel, formatMoscow, moneyExact, num, plural, pluralWord } from "@/lib/format";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Пользователи приложения: слева список с поиском, справа карточка аккаунта.
 *
 * Колонка списка фиксированной ширины и не сжимается: на гибкой ширине баланс
 * и чипы способа входа переставали помещаться. Карточка прижата к списку, а не
 * растянута: на широком мониторе тянуть плитки на тысячу пикселей незачем.
 *
 * На телефоне это два экрана: список, а по нажатию — карточка с «Назад». Номер
 * открытого аккаунта живёт в адресе, так что ссылку на карточку можно переслать.
 */

type Filters = { q: string; provider: Provider | ""; page: number; id: number | null };

const CODEC = {
  parse: (params: URLSearchParams): Filters => {
    const id = Number(params.get("id"));
    return {
      q: params.get("q") ?? "",
      provider: oneOf(params, "provider", ["", "local", "vk", "yandex"] as const),
      page: pageParam(params),
      id: Number.isInteger(id) && id > 0 ? id : null,
    };
  },
  serialize: (state: Filters) => ({
    q: state.q,
    provider: state.provider,
    page: state.page > 1 ? state.page : null,
    id: state.id,
  }),
};

const PROVIDER_TABS: ReadonlyArray<{ value: Provider | ""; label: string }> = [
  { value: "", label: "Все" },
  { value: "local", label: "Почта" },
  { value: "vk", label: "VK" },
  { value: "yandex", label: "Яндекс" },
];

type Load = "loading" | "ready" | "error";

export function AppUsersClient() {
  const [filters, setFilters] = useUrlQuery(CODEC);
  const [draft, setDraft] = useState(filters.q);
  const pushed = useRef(filters.q);
  const [list, setList] = useState<AppUserList | null>(null);
  const [listState, setListState] = useState<Load>("loading");
  const [listKey, setListKey] = useState(0);

  // Назад/вперёд браузера меняют адрес — поле поиска идёт за ним.
  useEffect(() => {
    if (filters.q !== pushed.current) {
      pushed.current = filters.q;
      setDraft(filters.q);
    }
  }, [filters.q]);

  useEffect(() => {
    const timer = setTimeout(() => {
      const q = draft.trim();
      pushed.current = q;
      setFilters((prev) => (prev.q === q ? prev : { ...prev, q, page: 1 }));
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [draft, setFilters]);

  useEffect(() => {
    let cancelled = false;
    setListState((prev) => (list && prev === "ready" ? prev : "loading"));
    fetchAppUsers({ q: filters.q, provider: filters.provider, page: filters.page })
      .then((data) => {
        if (cancelled) return;
        setList(data);
        setListState("ready");
      })
      .catch(() => {
        if (!cancelled) setListState("error");
      });
    return () => {
      cancelled = true;
    };
    // `list` намеренно не в зависимостях: он только решает, мигать ли скелетоном.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters.q, filters.provider, filters.page, listKey]);

  const open = useCallback(
    (id: number | null) => setFilters((prev) => ({ ...prev, id })),
    [setFilters],
  );

  const totalPages = list ? Math.max(1, Math.ceil(list.total / PAGE_SIZE)) : 1;

  return (
    <AdminPage title="Пользователи" description="Аккаунты мобильного приложения" width="full" fill>
      {/* На широком экране страница в высоту окна и сама не прокручивается:
          у списка и у карточки по своей прокрутке. Иначе длинный список уводил
          страницу вниз, а карточка оставалась наверху. */}
      <div className="mt-4 flex items-start gap-6 lg:min-h-0 lg:flex-1 lg:items-stretch">
        <section
          className={`w-full flex-col gap-3 lg:flex lg:min-h-0 lg:w-auto lg:shrink-0 lg:grow-0 lg:basis-[400px] ${
            filters.id ? "hidden" : "flex"
          }`}
        >
          <label className="flex h-11 shrink-0 items-center gap-2 rounded-xl border border-neutral-border bg-white px-3 shadow-sm focus-within:border-primary">
            <Icon name="search" className="text-[20px] text-gray-400" />
            <input
              type="search"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="Почта, имя, телефон или id"
              className="min-w-0 flex-1 border-0 bg-transparent p-0 text-base text-neutral-text outline-none placeholder:text-gray-400 focus:ring-0"
            />
          </label>

          <div className="inline-flex shrink-0 gap-1 self-start rounded-lg bg-[#f0f2f4] p-1">
            {PROVIDER_TABS.map((tab) => {
              const active = tab.value === filters.provider;
              return (
                <button
                  key={tab.value || "all"}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setFilters((prev) => ({ ...prev, provider: tab.value, page: 1 }))}
                  className={`rounded-md px-3.5 py-2 text-[13px] transition-colors ${
                    active
                      ? "bg-white font-bold text-primary shadow-sm"
                      : "font-semibold text-neutral-text-secondary hover:text-neutral-text"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          {listState === "loading" ? <AdminSkeleton rows={8} height="h-16" /> : null}
          {listState === "error" ? <AdminError onRetry={() => setListKey((key) => key + 1)} /> : null}
          {listState === "ready" && list && list.items.length === 0 ? (
            <AdminEmpty icon="search_off" title="Никого не нашлось" />
          ) : null}
          {listState === "ready" && list && list.items.length > 0 ? (
            <>
              <ul className="overflow-hidden rounded-2xl border border-gray-100 bg-white shadow-sm lg:min-h-0 lg:overflow-y-auto lg:overscroll-contain">
                {list.items.map((item) => (
                  <UserRow
                    key={item.id}
                    item={item}
                    price={list.generation_price}
                    active={item.id === filters.id}
                    onOpen={() => open(item.id)}
                  />
                ))}
              </ul>
              <div className="flex shrink-0 items-center justify-between gap-3 px-1">
                <span className="text-[13px] text-neutral-text-secondary">
                  {num((filters.page - 1) * PAGE_SIZE + 1)}–
                  {num(Math.min(filters.page * PAGE_SIZE, list.total))} из {num(list.total)}
                </span>
                <Pagination
                  page={filters.page}
                  totalPages={totalPages}
                  onChange={(page) => setFilters((prev) => ({ ...prev, page }))}
                  className=""
                />
              </div>
            </>
          ) : null}
        </section>

        <section
          className={`min-w-0 max-w-[760px] flex-1 lg:min-h-0 lg:overflow-y-auto lg:overscroll-contain ${
            filters.id ? "block" : "hidden lg:block"
          }`}
        >
          {filters.id ? (
            <UserCard
              key={filters.id}
              id={filters.id}
              onBack={() => open(null)}
              onGranted={() => setListKey((key) => key + 1)}
            />
          ) : (
            <AdminEmpty icon="person" title="Выберите пользователя" />
          )}
        </section>
      </div>
    </AdminPage>
  );
}

// ─── Список ───────────────────────────────────────────────────────────────────

function Avatar({
  account,
  size,
}: {
  account: { provider: string; email: string | null; full_name: string | null };
  size: "sm" | "lg";
}) {
  return (
    <span
      className={`flex shrink-0 items-center justify-center rounded-full font-bold text-white ${
        AVATAR_COLORS[account.provider] ?? "bg-slate-400"
      } ${size === "lg" ? "size-14 text-lg" : "size-10 text-[13px]"}`}
    >
      {initials(account)}
    </span>
  );
}

function generationsFor(kopecks: number, price: number | null): string | null {
  if (!price) return null;
  return plural(Math.floor(Math.max(kopecks, 0) / price), "генерация", "генерации", "генераций");
}

function UserRow({
  item,
  price,
  active,
  onOpen,
}: {
  item: AppUserListItem;
  price: number | null;
  active: boolean;
  onOpen: () => void;
}) {
  const left = generationsFor(item.balance - item.reserved_balance, price);
  return (
    <li className="border-b border-gray-100 last:border-0">
      <button
        type="button"
        onClick={onOpen}
        aria-current={active ? "true" : undefined}
        className={`flex min-h-16 w-full items-center gap-3 px-4 py-3 text-left transition-colors ${
          active ? "bg-primary/5 shadow-[inset_3px_0_0_var(--color-primary)]" : "hover:bg-gray-50 active:bg-gray-100"
        }`}
      >
        <Avatar account={item} size="sm" />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-semibold text-neutral-text">{accountTitle(item)}</span>
          <span className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-gray-400">
            <span className="font-mono">#{item.id}</span>
            <span>{PROVIDER_LABELS[item.provider] ?? item.provider}</span>
            <span>
              {item.generations
                ? plural(item.generations, "генерация", "генерации", "генераций")
                : "не генерировал"}
            </span>
            {item.deleted ? (
              <span className="rounded-full border border-red-200 bg-red-50 px-1.5 text-[11px] font-bold text-red-700">
                удалён
              </span>
            ) : null}
          </span>
        </span>
        <span className="shrink-0 text-right">
          {item.balance ? (
            <>
              <span className="block text-sm font-bold tabular-nums text-neutral-text">{moneyExact(item.balance)}</span>
              {left ? <span className="block text-xs text-neutral-text-secondary">{left}</span> : null}
            </>
          ) : (
            <span className="text-sm text-gray-300">0</span>
          )}
        </span>
      </button>
    </li>
  );
}

// ─── Карточка ─────────────────────────────────────────────────────────────────

function UserCard({ id, onBack, onGranted }: { id: number; onBack: () => void; onGranted: () => void }) {
  const [days, setDays] = useState<Period>(30);
  const [card, setCard] = useState<AppUserCard | null>(null);
  const [state, setState] = useState<Load>("loading");
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    fetchAppUser(id, days)
      .then((data) => {
        if (cancelled) return;
        setCard(data);
        setState("ready");
      })
      .catch(() => {
        if (!cancelled) setState("error");
      });
    return () => {
      cancelled = true;
    };
  }, [id, days, reloadKey]);

  const back = (
    <button
      type="button"
      onClick={onBack}
      className="mb-3 inline-flex min-h-11 items-center gap-1.5 text-sm font-bold text-neutral-text-secondary hover:text-neutral-text lg:hidden"
    >
      <Icon name="arrow_back" className="text-[20px]" />
      Все пользователи
    </button>
  );

  if (state === "loading" && !card) {
    return (
      <>
        {back}
        <AdminSkeleton rows={4} height="h-36" />
      </>
    );
  }
  if (state === "error" && !card) {
    return (
      <>
        {back}
        <AdminError text="Не удалось загрузить аккаунт." onRetry={() => setReloadKey((key) => key + 1)} />
      </>
    );
  }
  if (!card) return null;

  const { account, balance, stats } = card;

  return (
    <div className="flex flex-col gap-4">
      {back}

      <div className="flex items-start gap-4 rounded-2xl border border-gray-100 bg-white p-5 shadow-sm sm:p-6">
        <Avatar account={account} size="lg" />
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-xl font-bold text-neutral-text">{accountTitle(account)}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-neutral-text-secondary">
            <span className="font-mono">#{account.id}</span>
            <span className="inline-flex items-center gap-1">
              <Icon name="login" className="text-[16px]" />
              {PROVIDER_LABELS[account.provider] ?? account.provider}
            </span>
            {account.full_name && account.email ? <span>{account.full_name}</span> : null}
            {account.phone && (account.email || account.full_name) ? <span>{account.phone}</span> : null}
            <span>с {formatMoscow(account.created_at).replace(/,.*$/, "")}</span>
            {account.last_seen_at ? (
              <span className="inline-flex items-center gap-1.5">
                <span className="size-1.5 rounded-full bg-emerald-500" />
                был {formatMoscow(account.last_seen_at)}
              </span>
            ) : null}
            {account.deleted ? (
              <span className="rounded-full border border-red-200 bg-red-50 px-2 text-xs font-bold text-red-700">
                аккаунт удалён
              </span>
            ) : null}
          </div>
        </div>
        <CopyId id={account.id} />
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Tile icon="account_balance_wallet" tone="emerald" tag="баланс" value={moneyExact(balance.balance)}>
          {balance.generations_left !== null
            ? `хватит на ${plural(balance.generations_left, "генерацию", "генерации", "генераций")}`
            : "цена генерации не задана"}
          {balance.reserved_balance > 0 ? ` · ${moneyExact(balance.reserved_balance)} в резерве` : ""}
        </Tile>
        <Tile icon="star_shine" tone="blue" tag="всего" value={num(stats.total)}>
          {stats.total ? (
            <>
              {num(stats.completed)} готово
              {stats.failed ? (
                <span className="text-error-text">
                  {" "}
                  · {plural(stats.failed, "ошибка", "ошибки", "ошибок")}
                </span>
              ) : null}
              {stats.in_progress ? ` · ${num(stats.in_progress)} идёт` : ""}
            </>
          ) : (
            "ещё не генерировал"
          )}
        </Tile>
        <Tile
          icon="event"
          tone="violet"
          tag="первая"
          value={stats.first_at ? shortDate(stats.first_at) : "—"}
        >
          {stats.first_at ? timeOf(stats.first_at) : ""}
        </Tile>
      </div>

      <GrantForm
        card={card}
        onDone={() => {
          setReloadKey((key) => key + 1);
          onGranted();
        }}
      />

      <Activity card={card} days={days} onDays={setDays} />

      <History jobs={card.jobs} transactions={card.transactions} />
    </div>
  );
}

const TONES = {
  emerald: ["bg-emerald-50", "text-emerald-600"],
  blue: ["bg-blue-50", "text-blue-600"],
  violet: ["bg-violet-50", "text-violet-600"],
} as const;

function Tile({
  icon,
  tone,
  tag,
  value,
  children,
}: {
  icon: IconName;
  tone: keyof typeof TONES;
  tag: string;
  value: string;
  children: React.ReactNode;
}) {
  const [bg, fg] = TONES[tone];
  return (
    <div className="rounded-2xl border border-gray-100 bg-white p-5 shadow-sm">
      <div className="mb-3 flex items-center justify-between">
        <span className={`flex size-11 items-center justify-center rounded-xl ${bg}`}>
          <Icon name={icon} className={`text-2xl ${fg}`} />
        </span>
        <span className="rounded-md bg-[#f0f2f4] px-2 py-1 text-[11px] font-semibold uppercase tracking-wide text-neutral-text-secondary">
          {tag}
        </span>
      </div>
      <p className="text-3xl font-bold leading-none text-neutral-text">{value}</p>
      <p className="mt-1.5 text-sm text-neutral-text-secondary">{children}</p>
    </div>
  );
}

function CopyId({ id }: { id: number }) {
  const toast = useToast();
  return (
    <button
      type="button"
      title="Скопировать id"
      aria-label="Скопировать id"
      onClick={() => {
        void navigator.clipboard?.writeText(String(id)).then(() => toast(`id ${id} скопирован`));
      }}
      className="flex size-10 shrink-0 items-center justify-center rounded-lg text-neutral-text-secondary transition-colors hover:bg-gray-100 hover:text-neutral-text"
    >
      <Icon name="content_copy" className="text-[20px]" />
    </button>
  );
}

// ─── Начисление ───────────────────────────────────────────────────────────────

const QUICK_RUB = [100, 500, 1000];

function GrantForm({ card, onDone }: { card: AppUserCard; onDone: () => void }) {
  const toast = useToast();
  const [sum, setSum] = useState("500");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const requestKey = useRef(newRequestKey());

  const price = card.balance.generation_price;
  const rubles = Number.parseInt(sum, 10);
  const valid = Number.isInteger(rubles) && rubles >= 1 && rubles <= MAX_GRANT_RUB;
  const amount = valid ? rubles * 100 : 0;
  const ready = valid && reason.trim().length > 0 && !busy;
  const worth = valid ? generationsFor(amount, price) : null;

  async function submit() {
    if (!ready) return;
    setBusy(true);
    setError("");
    try {
      const result = await grantBalance(card.account.id, {
        amount,
        reason: reason.trim(),
        request_key: requestKey.current,
      });
      requestKey.current = newRequestKey();
      setReason("");
      toast(
        result.repeated
          ? "Это начисление уже прошло"
          : `${accountTitle(card.account)}: +${moneyExact(result.amount)}`,
      );
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось начислить.");
    } finally {
      setBusy(false);
    }
  }

  if (card.account.deleted) return null;

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
      className="rounded-2xl border border-gray-100 bg-white p-5 shadow-sm sm:p-6"
    >
      <h3 className="mb-4 flex items-center gap-2 text-base font-bold text-neutral-text">
        <Icon name="add_card" className="text-[22px] text-primary" />
        Начислить баланс
      </h3>
      <div className="flex max-w-[460px] flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex h-11 w-36 items-center gap-1 rounded-xl border border-neutral-border bg-white px-3 focus-within:border-primary">
            <input
              value={sum}
              inputMode="numeric"
              aria-label="Сумма в рублях"
              onChange={(event) => {
                setSum(event.target.value.replace(/\D/g, "").slice(0, 5));
                setError("");
              }}
              className="min-w-0 flex-1 border-0 bg-transparent p-0 text-base font-bold tabular-nums text-neutral-text outline-none focus:ring-0"
            />
            <span className="text-base font-bold text-gray-400">₽</span>
          </label>
          {QUICK_RUB.map((value) => (
            <button
              key={value}
              type="button"
              onClick={() => {
                setSum(String(value));
                setError("");
              }}
              className={`h-9 rounded-full border px-3 text-[13px] font-bold transition-colors ${
                rubles === value
                  ? "border-primary bg-primary/5 text-primary"
                  : "border-neutral-border text-neutral-text hover:border-primary hover:text-primary"
              }`}
            >
              {num(value)} ₽
            </button>
          ))}
        </div>
        {sum && !valid ? (
          <p className="-mt-2 text-sm text-error-text">От 1 до {num(MAX_GRANT_RUB)} ₽ за раз</p>
        ) : worth ? (
          <p className="-mt-2 text-sm text-neutral-text-secondary">
            Это <b className="text-neutral-text">{worth}</b> по {moneyExact(price)}
          </p>
        ) : null}

        <input
          value={reason}
          maxLength={500}
          onChange={(event) => setReason(event.target.value)}
          placeholder="Причина"
          className="h-11 w-full rounded-xl border border-neutral-border px-3 text-base text-neutral-text outline-none placeholder:text-gray-400 focus:border-primary focus:ring-0"
        />

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="submit"
            disabled={!ready}
            className="inline-flex h-11 items-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white transition hover:bg-primary-dark active:scale-[.97] disabled:bg-gray-200 disabled:text-gray-400 disabled:active:scale-100"
          >
            {busy ? <Icon name="progress_activity" className="animate-spin text-[18px]" /> : null}
            {valid ? `Начислить ${moneyExact(amount)}` : "Начислить"}
          </button>
          {valid ? (
            <span className="text-sm text-neutral-text-secondary">
              станет <b className="text-neutral-text">{moneyExact(card.balance.balance + amount)}</b>
            </span>
          ) : null}
        </div>
        {error ? <p className="text-sm text-error-text">{error}</p> : null}
      </div>
    </form>
  );
}

// ─── Активность ───────────────────────────────────────────────────────────────

function Activity({
  card,
  days,
  onDays,
}: {
  card: AppUserCard;
  days: Period;
  onDays: (days: Period) => void;
}) {
  const { stats, daily } = card;
  const max = Math.max(1, ...daily.map((d) => d.total));
  const middle = daily[Math.floor(daily.length / 2)];
  const empty = daily.every((d) => !d.total);

  return (
    <div className="rounded-2xl border border-gray-100 bg-white p-5 shadow-sm sm:p-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h3 className="flex items-center gap-2 text-base font-bold text-neutral-text">
          <Icon name="bar_chart" className="text-[22px] text-primary" />
          Генерации по дням
        </h3>
        <div className="inline-flex gap-1 rounded-lg bg-[#f0f2f4] p-1">
          {PERIODS.map((value) => (
            <button
              key={value}
              type="button"
              aria-pressed={value === days}
              onClick={() => onDays(value)}
              className={`rounded-md px-3 py-1.5 text-[12px] transition-colors ${
                value === days
                  ? "bg-white font-bold text-primary shadow-sm"
                  : "font-semibold text-neutral-text-secondary hover:text-neutral-text"
              }`}
            >
              {value} {pluralWord(value, "день", "дня", "дней")}
            </button>
          ))}
        </div>
      </div>

      {empty ? (
        <p className="text-sm text-neutral-text-secondary">За этот период генераций не было</p>
      ) : (
      <>
      <div className="flex h-32 items-end gap-[2px]">
        {daily.map((day) => (
          <div key={day.day} className="group relative flex h-full flex-1 items-end">
            <div
              className={`w-full rounded-t transition-colors ${
                day.total ? "bg-primary/80 group-hover:bg-primary" : "bg-gray-100"
              }`}
              style={{ height: day.total ? `${Math.max(6, (day.total / max) * 100)}%` : 3 }}
            />
            {day.total ? (
              <span className="pointer-events-none absolute -top-8 left-1/2 z-10 hidden -translate-x-1/2 whitespace-nowrap rounded-md bg-[#0f1623] px-2 py-1 text-[11px] font-semibold text-white group-hover:block">
                {dayLabel(day.day)}: {num(day.total)}
                {day.failed ? `, ошибок ${num(day.failed)}` : ""}
              </span>
            ) : null}
          </div>
        ))}
      </div>
      {daily.length ? (
        <div className="mt-2 flex justify-between text-[11px] text-gray-400">
          <span>{dayLabel(daily[0]!.day)}</span>
          {middle ? <span>{dayLabel(middle.day)}</span> : null}
          <span>{dayLabel(daily[daily.length - 1]!.day)}</span>
        </div>
      ) : null}
      </>
      )}

      <dl className="mt-5 grid grid-cols-2 gap-4 border-t border-gray-100 pt-4 text-sm sm:grid-cols-4">
        <Fact label="Чаще всего">
          {stats.peak_hour !== null ? `${stats.peak_hour}:00–${(stats.peak_hour + 1) % 24}:00` : "—"}
        </Fact>
        <Fact label="Среднее время">{seconds(stats.avg_duration_seconds)}</Fact>
        <Fact label="Последняя">{stats.last_at ? formatMoscow(stats.last_at) : "—"}</Fact>
        <Fact label="Потрачено">{moneyExact(stats.spent)}</Fact>
      </dl>
    </div>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-neutral-text-secondary">{label}</dt>
      <dd className="mt-0.5 truncate font-bold text-neutral-text">{children}</dd>
    </div>
  );
}

// ─── История ──────────────────────────────────────────────────────────────────

function History({ jobs, transactions }: { jobs: AppUserJob[]; transactions: AppUserTransaction[] }) {
  const [tab, setTab] = useState<"jobs" | "money">("jobs");
  const [viewer, setViewer] = useState<{ images: string[]; index: number } | null>(null);
  // Листаются только генерации с картинкой: у неудачной смотреть нечего.
  const photos = jobs.map((job) => job.image_url || job.thumbnail_url).filter((url): url is string => !!url);
  const tabClass = (active: boolean) =>
    `-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-3 text-[15px] transition-colors ${
      active
        ? "border-primary font-bold text-primary"
        : "border-transparent font-semibold text-neutral-text-secondary hover:text-neutral-text"
    }`;

  return (
    <div className="overflow-hidden rounded-2xl border border-gray-100 bg-white shadow-sm">
      <div className="flex gap-1 border-b border-neutral-border px-3">
        <button type="button" aria-pressed={tab === "jobs"} onClick={() => setTab("jobs")} className={tabClass(tab === "jobs")}>
          <Icon name="star_shine" className="text-[19px]" />
          Генерации
        </button>
        <button type="button" aria-pressed={tab === "money"} onClick={() => setTab("money")} className={tabClass(tab === "money")}>
          <Icon name="receipt_long" className="text-[19px]" />
          Баланс
        </button>
      </div>

      {tab === "jobs" ? (
        jobs.length ? (
          <ul className="divide-y divide-gray-100">
            {jobs.map((job) => (
              <JobRow
                key={job.id}
                job={job}
                onOpen={() => {
                  const url = job.image_url || job.thumbnail_url;
                  if (url) setViewer({ images: photos, index: Math.max(0, photos.indexOf(url)) });
                }}
              />
            ))}
          </ul>
        ) : (
          <p className="px-5 py-12 text-center text-sm text-neutral-text-secondary">Генераций нет</p>
        )
      ) : transactions.length ? (
        <ul className="divide-y divide-gray-100">
          {transactions.map((tx) => (
            <TransactionRow key={tx.id} tx={tx} />
          ))}
        </ul>
      ) : (
        <p className="px-5 py-12 text-center text-sm text-neutral-text-secondary">Операций нет</p>
      )}

      <Lightbox
        state={viewer}
        onIndexChange={(index) => setViewer((prev) => (prev ? { ...prev, index } : prev))}
        onClose={() => setViewer(null)}
      />
    </div>
  );
}

const JOB_STATUS: Record<string, { label: string; className: string }> = {
  completed: { label: "Готово", className: "bg-emerald-50 text-emerald-700" },
  failed: { label: "Ошибка", className: "bg-red-50 text-red-700" },
  processing: { label: "Идёт", className: "bg-blue-50 text-blue-700" },
  pending: { label: "В очереди", className: "bg-gray-100 text-gray-600" },
};

function JobRow({ job, onOpen }: { job: AppUserJob; onOpen: () => void }) {
  const status = JOB_STATUS[job.status] ?? { label: job.status, className: "bg-gray-100 text-gray-600" };
  const thumb = job.thumbnail_url || job.image_url;
  const failed = job.status === "failed";
  return (
    <li className={`flex gap-4 px-5 py-3.5 ${job.error_detail ? "items-start" : "items-center"}`}>
      {thumb ? (
        <button
          type="button"
          onClick={onOpen}
          aria-label="Открыть фото"
          className="shrink-0 overflow-hidden rounded-lg transition-transform active:scale-[.97]"
        >
          {/* eslint-disable-next-line @next/next/no-img-element -- файл из S3, оптимизатору тут делать нечего */}
          <img src={thumb} alt="" className="size-12 object-cover" loading="lazy" />
        </button>
      ) : (
        <span
          className={`flex size-12 shrink-0 items-center justify-center rounded-lg ${failed ? "bg-red-50" : "bg-gray-100"}`}
        >
          <Icon name={failed ? "broken_image" : "image"} className={`text-[22px] ${failed ? "text-red-400" : "text-gray-400"}`} />
        </span>
      )}
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-semibold text-neutral-text">
          {job.title || (job.mode === "architecture" ? "Фасад" : "Интерьер")}
        </span>
        {job.error_message ? (
          <>
            <span className="block text-xs text-error-text">{job.error_message}</span>
            {/* Сырой ответ целиком: по короткой подписи не понять, DNS это,
                сеть или ключ. Всплывающая подсказка обрезала его и не
                открывалась с телефона. */}
            {job.error_detail ? (
              <span className="mt-0.5 block whitespace-pre-wrap break-words font-mono text-[11px] leading-snug text-gray-500">
                {job.error_detail}
              </span>
            ) : null}
          </>
        ) : job.duration_seconds !== null ? (
          <span className="block text-xs text-gray-400">за {seconds(job.duration_seconds)}</span>
        ) : null}
      </span>
      <span className="shrink-0 text-right">
        <span className="block whitespace-nowrap text-[13px] text-neutral-text">{formatMoscow(job.created_at)}</span>
        <span className={`mt-1 inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold ${status.className}`}>
          <span className="size-1.5 rounded-full bg-current" />
          {status.label}
        </span>
      </span>
    </li>
  );
}

const TX_STATUS: Record<string, string> = {
  pending: "в резерве",
  failed: "не прошла",
  reversed: "отменена",
};

function transactionTitle(tx: AppUserTransaction): string {
  if (tx.operation === "admin_balance_grant") return `Начислил ${tx.admin_name ?? "админ"}`;
  if (tx.operation === "admin_balance_set") return `Баланс изменил ${tx.admin_name ?? "админ"}`;
  return tx.description || (tx.type === "credit" ? "Пополнение" : "Списание");
}

function TransactionRow({ tx }: { tx: AppUserTransaction }) {
  const credit = tx.type === "credit";
  const note = TX_STATUS[tx.status];
  return (
    <li className="flex items-center gap-4 px-5 py-3.5">
      <span
        className={`w-28 shrink-0 text-[15px] font-bold tabular-nums ${
          tx.status === "failed" || tx.status === "reversed"
            ? "text-gray-400 line-through decoration-1"
            : tx.status === "pending"
              ? "text-gray-400"
              : credit
                ? "text-neutral-text"
                : "text-amber-700"
        }`}
      >
        {credit ? "+" : "−"} {moneyExact(tx.amount)}
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-semibold text-neutral-text">{transactionTitle(tx)}</span>
        {tx.reason || note ? (
          <span className="block truncate text-xs text-gray-400">
            {[note, tx.reason].filter(Boolean).join(" · ")}
          </span>
        ) : null}
      </span>
      <span className="shrink-0 whitespace-nowrap text-[13px] text-neutral-text-secondary">{formatMoscow(tx.created_at)}</span>
    </li>
  );
}

// ─── Даты ─────────────────────────────────────────────────────────────────────

const SHORT_DATE = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Moscow", day: "numeric", month: "short" });
const YEAR_TIME = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

/** «14 авг.» крупно в плитке, без точки сокращения. */
function shortDate(value: string): string {
  return SHORT_DATE.format(new Date(value)).replace(".", "");
}

/** «2026 г., 19:32» под датой: год и время первой генерации. */
function timeOf(value: string): string {
  return `${YEAR_TIME.format(new Date(value))} МСК`;
}
