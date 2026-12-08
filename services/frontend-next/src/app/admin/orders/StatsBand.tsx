"use client";

import { useState } from "react";

import { BarList } from "@/components/analytics/BarList";
import { Card } from "@/components/analytics/Card";
import { comparisonNote, delta } from "@/components/analytics/delta";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { TimelineChart } from "@/components/analytics/TimelineChart";
import { Icon, type IconName } from "@/components/icons";
import { usePhone } from "@/components/cabinet/usePhone";
import type { AdminOrdersStats } from "@/lib/admin-orders";
import { DASH, num, pct, plural } from "@/lib/format";
import { fmtMoney, toNum } from "@/lib/orders";

import { PERIODS } from "./filters";

/**
 * Шапка раздела: сколько заказов идёт через площадку и есть ли работа.
 *
 * Экран отвечает на два разных вопроса, и смешивать их нельзя. «Сколько у нас
 * заказов» — это шапка: числа по всей площадке за всё время и за окно. «Что
 * сейчас не так» — это лента под ней. Поэтому окно сводки (7/30/90 дней) НЕ
 * фильтрует ленту: иначе, посмотрев недельную сводку, админ терял бы из списка
 * всё, что старше недели, ни разу об этом не попросив.
 *
 * Зато числа кликабельны, и это не украшение. «7 зависших» без перехода
 * остаётся числом, а найти эти семь глазами по ленте в четыреста строк нельзя.
 * Каждая такая плитка ставит свой отбор и ничего больше.
 *
 * График — общий `TimelineChart` аналитики, а не свой. Второй график по дням
 * на том же сайте разошёлся бы с первым сеткой и цветом, и на соседних
 * вкладках это читалось бы как два разных отчёта про разное.
 */

type Props = {
  stats: AdminOrdersStats | null;
  /** Сводка грузится отдельно от ленты и не обязана её задерживать. */
  loading: boolean;
  /** Сводка не приехала. Лента при этом на месте: числа сверху не критичны. */
  failed: boolean;
  days: number;
  onDaysChange: (days: number) => void;
  /** Отбор, который ставит плитка. */
  onFilter: (patch: Record<string, string | number | boolean | null>) => void;
  activeCompanyId: number | null;
  onRetry: () => void;
};

type Tile = {
  key: string;
  icon: IconName;
  label: string;
  value: string;
  hint: string;
  /** Плитка без перехода — просто число: «всего» отбором не выражается. */
  filter?: Record<string, string | number | boolean | null>;
};

export function StatsBand({
  stats,
  loading,
  failed,
  days,
  onDaysChange,
  onFilter,
  activeCompanyId,
  onRetry,
}: Props) {
  // На телефоне сводка свёрнута: четыре плитки, четыре плитки внимания,
  // график и топ компаний уводили ленту на три-четыре экрана вниз, а за
  // лентой сюда и приходят. В шапке свёрнутого блока стоят два числа, ради
  // которых сводку открывают чаще всего.
  const phone = usePhone();
  const [expanded, setExpanded] = useState(false);

  if (failed && !stats) {
    return (
      <Card className="mb-5">
        <div className="flex flex-wrap items-center gap-3">
          <Icon name="cloud_off" className="text-[22px] text-neutral-text-secondary" />
          <p className="text-sm text-neutral-text">
            Сводка не загрузилась. Список заказов ниже это не затрагивает.
          </p>
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text hover:bg-gray-50"
          >
            <Icon name="refresh" className="text-base" />
            Повторить
          </button>
        </div>
      </Card>
    );
  }

  if (!stats) return <Skeleton />;

  const { totals, period } = stats;
  const revenue = toNum(period.revenue) ?? 0;

  const tiles: Tile[] = [
    {
      key: "orders",
      icon: "shopping_bag",
      label: "Всего заказов",
      value: num(totals.orders),
      hint: `${plural(totals.customers, "покупатель", "покупателя", "покупателей")}, ${plural(
        totals.companies,
        "компания",
        "компании",
        "компаний",
      )}`,
    },
    {
      key: "active",
      icon: "inventory",
      label: "Сейчас в работе",
      value: num(totals.active),
      hint: "Всё, кроме выполненных и отменённых",
      filter: { active: "1", status: null, overdue: null, stuck: null },
    },
    {
      key: "period",
      icon: "calendar_month",
      label: `Заказов за ${days} дней`,
      value: num(period.orders),
      hint: growthNote(period.orders, period.orders_prev, days),
    },
    {
      key: "revenue",
      icon: "payments",
      label: `Выручка за ${days} дней`,
      value: fmtMoney(revenue),
      hint:
        period.avg_check === null
          ? "Средний чек считать не из чего: выполненных заказов нет"
          : `Средний чек ${fmtMoney(period.avg_check)}`,
    },
  ];

  const attention: Tile[] = [
    {
      key: "new",
      icon: "fiber_new",
      label: "Ждут компанию",
      value: num(totals.new),
      hint: "Заказ создан, но его ещё не приняли",
      filter: { status: "new", active: null, overdue: null, stuck: null },
    },
    {
      key: "stuck",
      icon: "hourglass_top",
      label: "Висят больше суток",
      value: num(totals.stuck),
      hint: "Не приняты и не обзвонены дольше 24 часов",
      // Отбор — то же условие, что и счётчик (`_STUCK` на сервере): под числом
      // 5 должно открыться пять заказов, а не все непринятые. Старые вперёд —
      // чтобы первым разбирали тот, что ждёт дольше всех.
      filter: { stuck: "1", sort: "oldest", status: null, active: null, overdue: null },
    },
    {
      key: "overdue",
      icon: "phone_callback",
      label: "Перезвон просрочен",
      value: num(totals.overdue_callback),
      hint: "Срок перезвона прошёл, заказ ещё в работе",
      filter: { overdue: "1", status: null, active: null, stuck: null },
    },
    {
      key: "cancelled",
      icon: "cancel",
      label: "Доля отмен",
      value: totals.cancel_rate === null ? DASH : (pct(totals.cancel_rate) ?? DASH),
      hint:
        totals.cancel_rate === null
          ? "Считать не из чего: ни один заказ ещё не завершился"
          : `${num(totals.cancelled)} из ${num(totals.completed + totals.cancelled)} завершённых`,
      filter: { status: "cancelled", active: null, overdue: null, stuck: null },
    },
  ];

  const labels = stats.daily.map((point) => formatDay(point.day));
  const values = stats.daily.map((point) => point.orders);

  if (phone && !expanded) {
    return (
      <button
        type="button"
        onClick={() => setExpanded(true)}
        aria-expanded={false}
        className={`mb-4 flex w-full items-center gap-3 rounded-xl border border-neutral-border bg-white px-4 py-3 text-left transition-colors hover:bg-gray-50 ${
          loading ? "opacity-60" : ""
        }`}
      >
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-bold text-neutral-text">Сводка за {days} дней</span>
          <span className="mt-0.5 block truncate text-xs text-neutral-text-secondary">
            {`${plural(totals.new, "новый", "новых", "новых")} · ${plural(
              totals.stuck,
              "висит больше суток",
              "висят больше суток",
              "висят больше суток",
            )} · ${plural(totals.overdue_callback, "просрочен", "просрочены", "просрочены")}`}
          </span>
        </span>
        <Icon name="keyboard_arrow_down" className="shrink-0 text-2xl text-neutral-text-secondary" />
      </button>
    );
  }

  return (
    <div className={`mb-5 flex flex-col gap-4 ${loading ? "opacity-60" : ""}`}>
      {phone ? (
        <button
          type="button"
          onClick={() => setExpanded(false)}
          aria-expanded
          className="flex items-center justify-between rounded-xl border border-neutral-border bg-white px-4 py-3 text-left"
        >
          <span className="text-sm font-bold text-neutral-text">Сводка за {days} дней</span>
          <Icon name="keyboard_arrow_up" className="text-2xl text-neutral-text-secondary" />
        </button>
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SegmentedControl
          options={PERIODS}
          value={days}
          onChange={onDaysChange}
          ariaLabel="Окно сводки"
          size="sm"
        />
        <p className="text-[13px] text-neutral-text-secondary">
          Окно меняет только числа сверху. Список ниже оно не фильтрует.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {tiles.map((tile) => (
          <TileCard key={tile.key} tile={tile} onFilter={onFilter} />
        ))}
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {attention.map((tile) => (
          <TileCard key={tile.key} tile={tile} compact onFilter={onFilter} />
        ))}
      </div>

      {/* `min-w-0` у ячеек и `grid-cols-1` обязательны: холст графика задаёт
          себе ширину сам, и колонка `auto` растягивалась под него — на телефоне
          сводка вылезала за экран на 60px, хотя сама страница не прокручивалась. */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1.6fr_1fr]">
        <Card
          className="min-w-0"
          title="Заказы по дням"
          hint={`Считаем по дате создания, по Москве. Всего за период: ${plural(
            period.orders,
            "заказ",
            "заказа",
            "заказов",
          )}.`}
        >
          <div className="relative mt-4 h-[220px] min-w-0 overflow-hidden">
            <TimelineChart labels={labels} values={values} title="Заказов" />
          </div>
        </Card>

        <Card
          className="min-w-0"
          title="Кто принимает заказы"
          hint={`Восемь компаний с наибольшим числом заказов за ${days} дней. Нажатие по строке оставляет в списке только её заказы.`}
        >
          <div className="mt-4">
            <BarList
              rows={stats.top_companies.map((company) => ({
                key: String(company.id),
                label: company.name,
                value: company.orders,
                selected: activeCompanyId === company.id,
                // Нажатие по строке — то же, что второй раз: снять отбор.
                // Отдельный ряд кнопок под теми же названиями был бы второй
                // копией этого списка.
                onSelect: () =>
                  onFilter({ company: activeCompanyId === company.id ? null : company.id }),
              }))}
              empty="За этот период заказов не было ни у одной компании."
            />
          </div>
        </Card>
      </div>
    </div>
  );
}

function TileCard({
  tile,
  compact = false,
  onFilter,
}: {
  tile: Tile;
  compact?: boolean;
  onFilter: Props["onFilter"];
}) {
  const body = (
    <>
      <div className="flex items-center gap-2">
        <Icon
          name={tile.icon}
          className={`${compact ? "text-base" : "text-lg"} text-neutral-text-secondary`}
        />
        <p className="text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
          {tile.label}
        </p>
      </div>
      <p className={`mt-1.5 font-bold text-neutral-text ${compact ? "text-xl" : "text-3xl"}`}>
        {tile.value}
      </p>
      <p className="mt-1 text-xs leading-snug text-neutral-text-secondary">{tile.hint}</p>
    </>
  );

  const shell = "rounded-xl border border-neutral-border bg-white p-4 text-left";

  if (!tile.filter) {
    return (
      <div className={shell} data-testid="admin-orders-tile">
        {body}
      </div>
    );
  }

  return (
    <button
      type="button"
      data-testid="admin-orders-tile"
      onClick={() => onFilter(tile.filter!)}
      className={`${shell} transition-colors hover:border-primary hover:bg-[#f7fbff]`}
    >
      {body}
      <span className="mt-2 inline-flex items-center gap-1 text-xs font-bold text-primary">
        Показать в списке
        <Icon name="arrow_forward" className="text-sm" />
      </span>
    </button>
  );
}

/**
 * Подпись под числом за период.
 *
 * Порог и формулировки берутся у аналитики (`components/analytics/delta.ts`), а
 * не пишутся заново: рост, который один экран называет шумом, не может быть
 * результатом на другом.
 */
function growthNote(orders: number, previous: number, days: number): string {
  const change = delta(orders, previous);
  if (change === null) return comparisonNote(previous, days, num);
  const sign = change > 0 ? "+" : change < 0 ? "−" : "";
  return `${sign}${pct(Math.abs(change)) ?? DASH} к предыдущим ${days} дням (было ${num(previous)})`;
}

/** «12 сен» — короткая подпись оси. Дата приходит как «2026-09-12». */
function formatDay(day: string): string {
  const date = new Date(`${day}T00:00:00`);
  if (Number.isNaN(date.getTime())) return day;
  return date.toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
}

function Skeleton() {
  return (
    <div className="mb-5 flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[0, 1, 2, 3].map((cell) => (
          <div
            key={cell}
            className="h-[104px] animate-pulse rounded-xl border border-neutral-border bg-white"
          />
        ))}
      </div>
      <div className="h-[280px] animate-pulse rounded-xl border border-neutral-border bg-white" />
    </div>
  );
}
