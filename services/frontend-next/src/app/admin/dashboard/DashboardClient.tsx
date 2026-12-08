"use client";

import { useCallback, useEffect, useState } from "react";

import Link from "next/link";

import { Tabs } from "@/components/admin/Tabs";
import { Icon, type IconName } from "@/components/icons";
import { Card } from "@/components/analytics/Card";
import { DateField as CalendarField } from "@/components/ui/DateField";
import {
  EMPTY_PERIOD,
  fetchDadataUsage,
  fetchFunnel,
  fetchRegistrations,
  fetchYandexCloudBalance,
  share,
  stepName,
  type DadataUsage,
  type FunnelResponse,
  type FunnelRole,
  type Period,
  type RegistrationsResponse,
  type YandexCloudBalance,
  fetchAttention,
  type Attention,
} from "@/lib/admin-dashboard";
import { DASH, moneyExact, num, pctOrDash } from "@/lib/format";

/**
 * Дашборд админки: регистрации за сегодня и неделю плюс две воронки онбординга.
 *
 * Загрузку начинает сам компонент. В оригинале обе воронки ждали события
 * `user-loaded` от auth-guard.js, а карточки регистраций не ждали ничего.
 * События в Next нет и быть не может: гейт отработал на сервере, страница
 * рисуется уже вошедшему, и ждать здесь нечего.
 *
 * Экран разделён на две вкладки, и это не оформление. Открывают дашборд, чтобы
 * увидеть состояние площадки: сколько регистраций и всё ли в порядке со
 * сторонними сервисами. Разбор онбординга — другой вопрос и другая работа: к
 * нему приходят с периодом, сравнивают шаги, ищут, где люди отваливаются. Две
 * воронки по шесть шагов, стоявшие сразу под счётчиками, занимали весь экран и
 * отвечали на вопрос, которого никто не задавал.
 *
 * Воронки не запрашиваются, пока их вкладка не открыта: это два запроса по
 * агрегатам таблицы событий, и платить за них при каждом заходе на дашборд
 * незачем.
 */

const CARDS: {
  key: string;
  label: string;
  period: string;
  icon: string;
  color: string;
  bg: string;
  read: (data: RegistrationsResponse) => number;
}[] = [
  {
    key: "companies_today",
    label: "Компании сегодня",
    period: "сегодня",
    icon: "storefront",
    color: "text-blue-600",
    bg: "bg-blue-50",
    read: (d) => d.companies.today,
  },
  {
    key: "companies_week",
    label: "Компании за 7 дней",
    period: "7 дней",
    icon: "storefront",
    color: "text-blue-600",
    bg: "bg-blue-50",
    read: (d) => d.companies.week,
  },
  {
    key: "specialists_today",
    label: "Специалисты сегодня",
    period: "сегодня",
    icon: "engineering",
    color: "text-emerald-600",
    bg: "bg-emerald-50",
    read: (d) => d.specialists.today,
  },
  {
    key: "specialists_week",
    label: "Специалисты за 7 дней",
    period: "7 дней",
    icon: "engineering",
    color: "text-emerald-600",
    bg: "bg-emerald-50",
    read: (d) => d.specialists.week,
  },
];

/**
 * Четыре исхода шага и цвет каждого.
 *
 * Цвет здесь несёт смысл, поэтому под воронкой стоит легенда. Правило то же,
 * что у оранжевого шага в воронке заказов: цвет, который что-то говорит,
 * обязан сказать это словами.
 */
const TONES = {
  started: { bar: "bg-blue-500", text: "text-blue-700", onBar: "text-white" },
  completed: { bar: "bg-emerald-500", text: "text-emerald-700", onBar: "text-white" },
  skipped: { bar: "bg-amber-500", text: "text-amber-700", onBar: "text-amber-900" },
  abandoned: { bar: "bg-rose-400", text: "text-rose-700", onBar: "text-rose-900" },
} as const;

type Tone = keyof typeof TONES;

const LEGEND: { tone: Tone; label: string }[] = [
  { tone: "started", label: "Начали" },
  { tone: "completed", label: "Завершили" },
  { tone: "skipped", label: "Пропустили" },
  { tone: "abandoned", label: "Покинули" },
];

type Tab = "summary" | "onboarding";

const TABS: { value: Tab; label: string }[] = [
  { value: "summary", label: "Сводка" },
  { value: "onboarding", label: "Онбординг" },
];

export function DashboardClient() {
  const [tab, setTab] = useState<Tab>("summary");
  const [period, setPeriod] = useState<Period>(EMPTY_PERIOD);
  /** Черновик полей ввода: период применяется кнопкой, а не каждым нажатием. */
  const [draft, setDraft] = useState<Period>(EMPTY_PERIOD);

  const [stats, setStats] = useState<RegistrationsResponse | null | "loading">("loading");
  const [attention, setAttention] = useState<Attention | "loading">("loading");
  const [dadata, setDadata] = useState<DadataUsage | null | "loading">("loading");
  const [cloud, setCloud] = useState<YandexCloudBalance | null | "loading">("loading");
  const [funnels, setFunnels] = useState<
    Record<FunnelRole, FunnelResponse | null | "loading">
  >({ company: "loading", specialist: "loading" });

  // Регистрации, расход DaData и баланс облака грузятся один раз: они не
  // зависят ни от выбранного периода, ни от вкладки — сводка открыта первой.
  useEffect(() => {
    let alive = true;
    fetchRegistrations().then((data) => {
      if (alive) setStats(data);
    });
    fetchAttention().then((data) => {
      if (alive) setAttention(data);
    });
    fetchDadataUsage().then((data) => {
      if (alive) setDadata(data);
    });
    fetchYandexCloudBalance().then((data) => {
      if (alive) setCloud(data);
    });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (tab !== "onboarding") return;
    let alive = true;
    setFunnels({ company: "loading", specialist: "loading" });
    Promise.all([fetchFunnel("company", period), fetchFunnel("specialist", period)]).then(
      ([company, specialist]) => {
        if (alive) setFunnels({ company, specialist });
      },
    );
    return () => {
      alive = false;
    };
  }, [period, tab]);

  const apply = useCallback(() => setPeriod(draft), [draft]);
  const reset = useCallback(() => {
    setDraft(EMPTY_PERIOD);
    setPeriod(EMPTY_PERIOD);
  }, []);

  return (
    <div className="flex flex-col gap-8">
      <Tabs value={tab} options={TABS} onChange={setTab} ariaLabel="Что показать" />

      {tab === "summary" ? (
        <section className="flex flex-col gap-4">
          <SectionHead
            icon="notifications"
            title="Требует внимания"
            note="Очереди, в которых кто-то ждёт ответа. Нажмите, чтобы открыть"
          />
          <AttentionTiles state={attention} />

          <SectionHead
            icon="person_add"
            title="Регистрации"
            note="Новые пользователи за сегодня и последние 7 дней"
          />

          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            {CARDS.map((card) => (
              <div
                key={card.key}
                className="rounded-2xl border border-neutral-border bg-white p-4 shadow-sm"
              >
                <div className="mb-3 flex items-center justify-between">
                  <div
                    className={`flex h-10 w-10 items-center justify-center rounded-xl ${card.bg}`}
                  >
                    <span className={`material-symbols-outlined text-[20px] ${card.color}`}>
                      {card.icon}
                    </span>
                  </div>
                  <span className="rounded-lg bg-gray-50 px-2 py-1 text-xs font-medium text-neutral-text-secondary">
                    {card.period}
                  </span>
                </div>
                {/* Прочерк здесь значит «сервер не ответил». Ноль регистраций
                    сервер прислал бы нулём: в модели оба поля объявлены int. */}
                <p className="mb-1 text-2xl font-bold leading-none tabular-nums text-neutral-text sm:text-3xl">
                  {stats === "loading" ? (
                    <span className="inline-block h-8 w-14 animate-pulse rounded bg-gray-200 align-middle" />
                  ) : (
                    num(stats ? card.read(stats) : null)
                  )}
                </p>
                <p className="text-xs text-neutral-text-secondary">{card.label}</p>
              </div>
            ))}
          </div>

          {stats === null ? (
            <p className="text-sm text-neutral-text-secondary">
              Счётчики регистраций не загрузились. Обновите страницу.
            </p>
          ) : null}

          <SectionHead
            icon="location_on"
            title="Подсказки адресов"
            note="Дневной лимит DaData: один на сайт и приложение"
          />
          <DadataCard state={dadata} />

          <SectionHead
            icon="payments"
            title="Баланс Yandex Cloud"
            note="Хранилище фото и видео"
          />
          <YandexCloudCard state={cloud} />
        </section>
      ) : (
        <section className="flex flex-col gap-4">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <SectionHead
              icon="task_alt"
              title="Онбординг"
              note="Как проходят шаги настройки профиля"
            />

            {/* На телефоне две даты делят строку пополам, кнопки — строкой
                ниже: в `flex-wrap` четыре элемента ложились лесенкой «С · По /
                Применить / Сбросить», и «Сбросить» оказывалась одна в ряду. */}
            <div className="grid w-full grid-cols-2 gap-2 sm:flex sm:w-auto sm:flex-wrap sm:items-end">
              <DateField
                label="С"
                value={draft.from}
                range={{ to: draft.to }}
                onChange={(from) => setDraft((d) => ({ ...d, from }))}
              />
              <DateField
                label="По"
                value={draft.to}
                range={{ from: draft.from }}
                onChange={(to) => setDraft((d) => ({ ...d, to }))}
              />
              <button
                type="button"
                onClick={apply}
                className="h-10 rounded-lg bg-primary px-4 text-sm font-semibold text-white transition-colors duration-fast ease-settle hover:bg-primary-dark"
              >
                Применить
              </button>
              <button
                type="button"
                onClick={reset}
                className="h-10 rounded-lg border border-neutral-border px-4 text-sm font-medium text-neutral-text-secondary transition-colors duration-fast ease-settle hover:bg-gray-50"
              >
                Сбросить
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <FunnelCard
              role="company"
              title="Компании"
              icon="storefront"
              iconClass="bg-blue-50 text-blue-600"
              state={funnels.company}
            />
            <FunnelCard
              role="specialist"
              title="Специалисты"
              icon="person"
              iconClass="bg-emerald-50 text-emerald-600"
              state={funnels.specialist}
            />
          </div>
        </section>
      )}
    </div>
  );
}

/**
 * Расход дневного лимита DaData.
 *
 * Зачем это на дашборде: лимит общий на ключ, и когда он кончается, подсказки
 * адресов и городов перестают работать разом на сайте и в приложении. Человек
 * в кабинете видит «сервис адресов недоступен» и больше ничего; узнать об этом
 * раньше него можно только здесь (NEC-287).
 *
 * Прочерк вместо числа значит «расход неизвестен», и рядом стоит причина. Ноль
 * на этом месте читался бы как «адресов сегодня не спрашивали» — то есть как
 * повод успокоиться.
 */
function DadataCard({ state }: { state: DadataUsage | null | "loading" }) {
  if (state === "loading") {
    return (
      <Card>
        <div className="h-5 w-40 animate-pulse rounded bg-gray-200" />
        <div className="mt-3 h-2 w-full animate-pulse rounded bg-gray-200" />
      </Card>
    );
  }

  if (state === null) {
    return (
      <Card>
        <p className="text-sm text-neutral-text-secondary">
          Расход лимита не загрузился. Обновите страницу.
        </p>
      </Card>
    );
  }

  const used = state.used;
  // Порог приезжает с сервера: своё число здесь было бы второй записью
  // настройки `DADATA_QUOTA_WARN_RATIO` у api-server.
  const tight = used !== null && used >= state.warn_at;
  // Доля для полосы. Больше единицы не рисуем: полоса длиннее дорожки не
  // говорит ничего, кроме того, что мы не умеем делить.
  const fill = used === null ? 0 : Math.min(1, used / Math.max(1, state.limit));
  const spent = Object.entries(state.services)
    .filter(([, count]) => count > 0)
    .sort(([a], [b]) => (a < b ? -1 : 1));

  return (
    <Card>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="text-2xl font-bold leading-none text-neutral-text">
          {used === null ? DASH : num(used)}
          <span className="text-base font-semibold text-neutral-text-secondary">
            {" "}
            из {num(state.limit)} запросов
          </span>
        </p>
        <p className="text-xs text-neutral-text-secondary">
          {state.date ? `за ${state.date}` : "за сегодня"}
        </p>
      </div>

      <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-gray-100">
        <div
          className={`h-full rounded-full transition-[width] duration-base ease-settle ${
            tight ? "bg-amber-500" : "bg-emerald-500"
          }`}
          style={{ width: `${fill * 100}%` }}
        />
      </div>

      <p className="mt-2 text-xs text-neutral-text-secondary">
        {used === null
          ? (state.reason ?? "Расход неизвестен")
          : `Осталось ${num(state.left)} запросов до конца суток.`}
      </p>

      {/* Цвет полосы здесь что-то говорит, значит обязан сказать это словами:
          правило то же, что у оранжевого шага воронки. Строка появляется
          только когда янтарная полоса действительно на экране. */}
      {tight ? (
        <p className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-xs leading-snug text-amber-700">
          Запас кончается. Когда лимит исчерпан, подсказки адресов и городов
          перестают работать у всех: и на сайте, и в приложении.
        </p>
      ) : null}

      {/* Только те сервисы, на которые что-то потратили. DaData отдаёт все
          шесть всегда, и в спокойный день это была бы строка из шести нулей
          под числом, которое уже сказало то же самое. */}
      {spent.length > 0 ? (
        <p className="mt-2 text-xs text-neutral-text-secondary">
          По сервисам DaData:{" "}
          {spent.map(([name, count]) => `${name} ${num(count)}`).join(", ")}.
        </p>
      ) : null}
    </Card>
  );
}

/**
 * Баланс платёжного аккаунта Yandex Cloud.
 *
 * Зачем это на дашборде: на этом счёте лежат фото и видео, и когда деньги
 * кончаются, облако приостанавливает аккаунт — картинки перестают открываться
 * разом на сайте и в приложении. О балансе ниже порога api-server шлёт push,
 * а здесь число видно заранее.
 *
 * Прочерк вместо числа значит «баланс неизвестен», и рядом стоит причина. Ноль
 * на этом месте читался бы как «деньги кончились».
 */
function YandexCloudCard({ state }: { state: YandexCloudBalance | null | "loading" }) {
  if (state === "loading") {
    return (
      <Card>
        <div className="h-7 w-32 animate-pulse rounded bg-gray-200" />
        <div className="mt-3 h-3 w-56 animate-pulse rounded bg-gray-200" />
      </Card>
    );
  }

  if (state === null) {
    return (
      <Card>
        <p className="text-sm text-neutral-text-secondary">
          Баланс не загрузился. Обновите страницу.
        </p>
      </Card>
    );
  }

  const balance = state.balance;
  // Сервер отдаёт рубли дробным числом, а форматтер считает в копейках.
  const kopecks = (rub: number) => Math.round(rub * 100);

  return (
    <Card>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p
          className={`text-2xl font-bold leading-none ${
            state.low ? "text-amber-700" : "text-neutral-text"
          }`}
        >
          {balance === null ? DASH : moneyExact(kopecks(balance))}
        </p>
        {state.account_name ? (
          <p className="text-xs text-neutral-text-secondary">{state.account_name}</p>
        ) : null}
      </div>

      <p className="mt-2 text-xs text-neutral-text-secondary">
        {balance === null
          ? (state.reason ?? "Баланс неизвестен")
          : `Уведомление придёт, когда останется меньше ${moneyExact(kopecks(state.warn_below))}.`}
      </p>

      {/* Цвет числа здесь что-то говорит, значит обязан сказать это словами —
          то же правило, что у янтарной полосы DaData. */}
      {state.low ? (
        <p className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-xs leading-snug text-amber-700">
          Денег почти не осталось. Когда они кончатся, облако приостановит
          аккаунт: фото и видео перестанут открываться и на сайте, и в
          приложении.
        </p>
      ) : null}

      {state.active === false ? (
        <p className="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-xs leading-snug text-amber-700">
          Платёжный аккаунт приостановлен.
        </p>
      ) : null}
    </Card>
  );
}

/**
 * Плитки очередей. Каждая — ссылка ровно на тот отбор, который она считает:
 * под «Висят больше суток: 5» открывается пять заказов, а не все.
 *
 * Пустая очередь остаётся на экране серой, а не исчезает: «сегодня нечего
 * модерировать» — тоже ответ, и его надо видеть. Прочерк — ручка не ответила.
 */
const ATTENTION: {
  key: keyof Attention;
  label: string;
  href: string;
  icon: IconName;
}[] = [
  { key: "moderation", label: "Ждут модерации", href: "/admin/videos/moderation", icon: "reviews" },
  { key: "newTickets", label: "Новые обращения", href: "/admin/support", icon: "support_agent" },
  { key: "unreadMessages", label: "Непрочитанные ответы", href: "/admin/support", icon: "mark_email_unread" },
  { key: "feedback", label: "Из приложения", href: "/admin/app-feedback?status=new", icon: "mobile" },
  { key: "ordersNew", label: "Заказы ждут компанию", href: "/admin/orders?status=new", icon: "fiber_new" },
  { key: "ordersStuck", label: "Заказы висят больше суток", href: "/admin/orders?stuck=1&sort=oldest", icon: "hourglass_top" },
  { key: "ordersOverdue", label: "Перезвон просрочен", href: "/admin/orders?overdue=1", icon: "phone_callback" },
];

function AttentionTiles({ state }: { state: Attention | "loading" }) {
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-4">
      {ATTENTION.map((tile) => {
        const value = state === "loading" ? undefined : state[tile.key];
        const hot = typeof value === "number" && value > 0;
        return (
          <Link
            key={tile.key}
            href={tile.href}
            className={`flex items-center gap-3 rounded-2xl border p-4 shadow-sm transition-colors ${
              hot
                ? "border-amber-200 bg-amber-50 hover:bg-amber-100"
                : "border-neutral-border bg-white hover:bg-gray-50"
            }`}
          >
            <span
              className={`flex size-10 shrink-0 items-center justify-center rounded-xl ${
                hot ? "bg-amber-100 text-amber-700" : "bg-[#f0f2f4] text-neutral-text-secondary"
              }`}
            >
              <Icon name={tile.icon} className="text-[20px]" />
            </span>
            <span className="min-w-0">
              <span className="block text-2xl font-bold leading-none tabular-nums text-neutral-text">
                {value === undefined ? (
                  <span className="inline-block h-6 w-10 animate-pulse rounded bg-gray-200 align-middle" />
                ) : (
                  num(value)
                )}
              </span>
              <span className="mt-1 block text-xs leading-tight text-neutral-text-secondary">
                {tile.label}
              </span>
            </span>
          </Link>
        );
      })}
    </div>
  );
}

function SectionHead({
  icon,
  title,
  note,
}: {
  icon: IconName;
  title: string;
  note: string;
}) {
  return (
    <div className="flex items-center gap-3">
      <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#f0f2f4]">
        <Icon name={icon} className="text-[18px] text-neutral-text-secondary" />
      </div>
      <div>
        <h2 className="text-base font-bold text-neutral-text">{title}</h2>
        <p className="text-xs text-neutral-text-secondary">{note}</p>
      </div>
    </div>
  );
}

function DateField({
  label,
  value,
  range,
  onChange,
}: {
  label: string;
  value: string;
  range: { from?: string; to?: string };
  onChange: (value: string) => void;
}) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs font-medium text-neutral-text-secondary">{label}</span>
      <CalendarField
        tone="compact"
        value={value}
        range={range}
        onChange={onChange}
        ariaLabel={label === "С" ? "Начало периода" : "Конец периода"}
        className="h-10"
        wrapperClassName="min-w-0 sm:w-40"
      />
    </div>
  );
}

/**
 * Воронка одной роли.
 *
 * Своя, а не `components/analytics/Funnel.tsx`: та отвечает на другой вопрос.
 * Там цепочка «показ, просмотр, корзина, оформление», один переход между
 * соседними шагами и одна полоса на шаг. Здесь у каждого шага четыре исхода
 * сразу, и человек может пропустить шаг, не покидая мастера. Свести это к
 * одной полосе значило бы потерять ровно то, ради чего экран открывают.
 */
function FunnelCard({
  role,
  title,
  icon,
  iconClass,
  state,
}: {
  role: FunnelRole;
  title: string;
  icon: string;
  iconClass: string;
  state: FunnelResponse | null | "loading";
}) {
  const steps = state !== "loading" && state ? state.steps : [];
  const hasAbandoned = steps.some((step) => step.abandoned > 0);
  const legend = LEGEND.filter((item) => item.tone !== "abandoned" || hasAbandoned);
  // Общая база ширины: иначе полосы соседних шагов несравнимы между собой.
  const maxStarted = Math.max(1, ...steps.map((step) => step.started));

  return (
    <Card>
      <div className="mb-4 flex items-center gap-3 border-b border-neutral-border pb-4">
        <div
          className={`flex h-10 w-10 items-center justify-center rounded-xl ${iconClass}`}
        >
          <span className="material-symbols-outlined text-[22px]">{icon}</span>
        </div>
        <div>
          <h3 className="text-base font-bold text-neutral-text">{title}</h3>
          <p className="text-xs text-neutral-text-secondary">
            {steps.length ? `Шагов в мастере: ${steps.length}` : "Шаги мастера настройки"}
          </p>
        </div>
      </div>

      {state === "loading" ? (
        <p className="py-12 text-center text-sm text-neutral-text-secondary">
          Загружаем воронку.
        </p>
      ) : state === null ? (
        // Отдельно от «нет данных»: там сервер ответил и сказать ему нечего,
        // здесь он не ответил вовсе, и менять период бессмысленно.
        <div className="flex flex-col items-center gap-2 py-12 text-center">
          <span className="material-symbols-outlined text-[44px] text-neutral-text-secondary">
            cloud_off
          </span>
          <p className="text-sm text-neutral-text-secondary">
            Воронка не загрузилась. Обновите страницу.
          </p>
        </div>
      ) : steps.length === 0 ? (
        <div className="flex flex-col items-center gap-2 py-12 text-center">
          <span className="material-symbols-outlined text-[44px] text-neutral-text-secondary">
            inbox
          </span>
          <p className="text-sm text-neutral-text-secondary">
            За выбранный период шагов не проходили.
          </p>
        </div>
      ) : (
        <>
          <div className="mb-5 flex flex-wrap items-center gap-4">
            {legend.map((item) => (
              <div key={item.tone} className="flex items-center gap-1.5">
                <div className={`h-3 w-3 rounded-sm ${TONES[item.tone].bar}`} />
                <span className="text-xs font-medium text-neutral-text-secondary">
                  {item.label}
                </span>
              </div>
            ))}
          </div>

          {steps.map((step, index) => {
            const previous = index > 0 ? steps[index - 1].started : null;
            const carried = previous === null ? null : share(step.started, previous);

            return (
              <div key={step.step} className="mb-4 last:mb-0">
                <div className="mb-2 flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="flex h-6 w-6 items-center justify-center rounded-md bg-gray-100 text-xs font-bold text-neutral-text-secondary">
                      {step.step}
                    </span>
                    <span className="text-sm font-semibold text-neutral-text">
                      {stepName(role, index, step.step)}
                    </span>
                  </div>
                  {index > 0 ? <Carried rate={carried} /> : null}
                </div>

                <div className="space-y-1.5">
                  <Bar
                    label="Начали"
                    value={step.started}
                    width={step.started / maxStarted}
                    rate={1}
                    tone="started"
                  />
                  <Bar
                    label="Завершили"
                    value={step.completed}
                    width={step.completed / maxStarted}
                    rate={share(step.completed, step.started)}
                    tone="completed"
                  />
                  <Bar
                    label="Пропустили"
                    value={step.skipped}
                    width={step.skipped / maxStarted}
                    rate={share(step.skipped, step.started)}
                    tone="skipped"
                  />
                  {step.abandoned > 0 ? (
                    <Bar
                      label="Покинули"
                      value={step.abandoned}
                      width={step.abandoned / maxStarted}
                      rate={share(step.abandoned, step.started)}
                      tone="abandoned"
                    />
                  ) : null}
                </div>

                {index < steps.length - 1 ? (
                  <div className="my-1 flex justify-center">
                    <span className="material-symbols-outlined text-[18px] text-gray-300">
                      arrow_downward
                    </span>
                  </div>
                ) : null}
              </div>
            );
          })}

          <p className="mt-4 text-[12.5px] leading-relaxed text-neutral-text-secondary">
            Процент справа от шага показывает, сколько людей дошло сюда с
            прошлого шага. Прочерк значит, что на прошлом шаге не было никого.
          </p>
        </>
      )}
    </Card>
  );
}

/**
 * Доля дошедших с прошлого шага.
 *
 * Стрелка вниз ставится строго ниже ста процентов. В оригинале сравнение было
 * `convPct < 100`, и ровно сто процентов показывали стрелку вверх, хотя роста
 * там нет: дошли все.
 */
function Carried({ rate }: { rate: number | null }) {
  if (rate === null) {
    return (
      <span className="text-xs font-bold text-neutral-text-secondary">
        {pctOrDash(null)}
      </span>
    );
  }

  const tone =
    rate < 0.7 ? "text-red-500" : rate < 0.9 ? "text-amber-500" : "text-emerald-500";
  return (
    <div className={`flex items-center gap-1 ${tone}`}>
      <span className="material-symbols-outlined text-[14px]">
        {rate < 1 ? "trending_down" : "trending_up"}
      </span>
      <span className="text-xs font-bold">{pctOrDash(rate)}</span>
    </div>
  );
}

function Bar({
  label,
  value,
  width,
  rate,
  tone,
}: {
  label: string;
  value: number;
  /** Доля от самого широкого шага: от 0 до 1. */
  width: number;
  /** Доля от «начали» этого шага. `null` значит, что считать не от чего. */
  rate: number | null;
  tone: Tone;
}) {
  const percent = Math.max(0, Math.min(100, width * 100));
  const colors = TONES[tone];

  // На телефоне подпись стоит над полосой, доля — справа от подписи: с
  // подписью в 76px слева и долей в 40px справа самой полосе на 320px
  // оставалось около 100px, и число внутри неё наезжало на край. Выше `sm`
  // раскладка прежняя: `sm:contents` распускает обёртку, и подпись с долей
  // встают в ту же строку, что полоса, доля — последней (`sm:order-last`).
  return (
    <div className="flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
      <div className="flex items-center justify-between sm:contents">
        <span className="text-xs text-neutral-text-secondary sm:w-[76px] sm:shrink-0 sm:text-right">
          {label}
        </span>
        <span
          className={`text-right text-xs font-semibold sm:order-last sm:w-10 ${colors.text}`}
        >
          {pctOrDash(rate)}
        </span>
      </div>
      <div className="relative h-7 w-full overflow-hidden rounded-lg bg-gray-50 sm:w-auto sm:flex-1">
        <div
          className={`h-full rounded-lg transition-[width] duration-drift ease-settle ${colors.bar}`}
          style={{ width: `${percent}%` }}
        />
        <span
          className={`absolute inset-y-0 left-2 flex items-center text-xs font-bold ${
            percent > 15 ? colors.onBar : "text-neutral-text"
          }`}
        >
          {num(value)}
        </span>
      </div>
    </div>
  );
}
