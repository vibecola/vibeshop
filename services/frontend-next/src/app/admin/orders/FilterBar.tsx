"use client";

import { useEffect, useRef, useState } from "react";

import { FilterSelect } from "@/components/admin/FilterSelect";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import { DateField as CalendarField } from "@/components/ui/DateField";
import type { AdminOrdersCompanyRow, AdminOrdersStats } from "@/lib/admin-orders";
import { num } from "@/lib/format";
import { STATUS, type OrderStatus } from "@/lib/orders";

import { CompanyPicker } from "./CompanyPicker";
import type { FilterValue, ScreenState } from "./filters";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Отбор ленты: строка поиска, компания, статусы и всё остальное.
 *
 * Поиск уходит на сервер, а не режет загруженную страницу. Заказов у площадки
 * не десятки, а тысячи: искать в тридцати строках, лежащих на экране, значит не
 * находить ничего, что не попало на первую страницу. Кабинет может позволить
 * себе фильтрацию на месте — у одной компании заказов немного, — админка не
 * может.
 *
 * Ввод уходит с задержкой в 300 мс и отдельно по Enter: запрос на каждую букву
 * перегружал бы и сеть, и базу, а ждать задержку, уже дописав слово, незачем.
 *
 * Статусы — ряд чипов со счётчиками, а не выпадающий список. Счётчик рядом с
 * подписью отвечает на «а есть ли там что-нибудь» до нажатия; в списке это
 * видно только после выбора. Числа берутся из сводки и потому считаются по всей
 * площадке, а не по текущему отбору: чип «Отменённые 12» рядом с уже
 * поставленным фильтром по компании означал бы другое.
 */


/**
 * Порядок чипов — порядок жизни заказа, а не алфавит и не частота.
 *
 * `confirmed` в ряду нет: живым заказам этот статус больше не присваивают
 * (подтверждение звонком сразу переводит в сборку), и чип по нему всегда
 * показывал бы пусто. В подписях истории он остаётся — там он про прошлое.
 */
const STATUS_CHIPS: OrderStatus[] = [
  "new",
  "awaiting_call",
  "callback_scheduled",
  "preparing",
  "ready_for_pickup",
  "in_delivery",
  "completed",
  "cancelled",
];

// Подписи читаются вместе с названием отбора на кнопке: «Стадия в работе»,
// «Тип доставка», «Сначала недавние».
const SORTS = [
  { value: "updated", label: "недавние" },
  { value: "created", label: "новые" },
  { value: "oldest", label: "старые" },
  { value: "amount", label: "дорогие" },
] as const;

const TYPES = [
  { value: "delivery", label: "доставка" },
  { value: "pickup", label: "самовывоз" },
] as const;

const STAGES = [
  { value: "1", label: "в работе" },
  { value: "0", label: "завершённые" },
] as const;

type Props = {
  state: ScreenState;
  stats: AdminOrdersStats | null;
  /** Имя выбранной компании из текущей выдачи: в ленте оно уже есть. */
  companyName: string | null;
  dirty: boolean;
  onFilter: (patch: Record<string, FilterValue>) => void;
  onReset: () => void;
};

/**
 * Сколько условий поставлено сверх поиска: число на кнопке «Фильтры» на
 * телефоне. Поиск не считается: он стоит рядом с кнопкой и виден сам.
 */
function activeFilters(state: ScreenState): number {
  let count = 0;
  if (state.companyId !== null) count += 1;
  if (state.active !== null) count += 1;
  if (state.type !== null) count += 1;
  if (state.status !== null) count += 1;
  if (state.sort !== "updated") count += 1;
  if (state.dateFrom || state.dateTo) count += 1;
  if (state.overdueCallback) count += 1;
  if (state.stuck) count += 1;
  if (state.includeTest) count += 1;
  return count;
}

export function FilterBar({ state, stats, companyName, dirty, onFilter, onReset }: Props) {
  // На телефоне поиск и кнопка «Фильтры (N)» стоят в одной строке, а всё
  // остальное уезжает в шторку: три выпадающих списка во всю ширину, девять
  // чипов, две даты и три тумблера занимали два экрана над лентой.
  const phone = usePhone();
  const [open, setOpen] = useState(false);
  const count = activeFilters(state);

  if (phone) {
    return (
      <>
        <div className="mb-3 flex items-center gap-2">
          <SearchField value={state.q} onSubmit={(q) => onFilter({ q: q || null })} />
          <button
            type="button"
            onClick={() => setOpen(true)}
            aria-haspopup="dialog"
            className={`inline-flex h-10 shrink-0 items-center gap-1.5 rounded-lg border px-3 text-sm font-bold transition-colors ${
              count > 0
                ? "border-primary bg-primary/10 text-primary"
                : "border-neutral-border bg-white text-neutral-text"
            }`}
          >
            <Icon name="tune" className="text-lg" />
            Фильтры{count > 0 ? ` (${num(count)})` : ""}
          </button>
        </div>

        {/* Чипы статусов остаются под рукой и на телефоне: это самый частый
            отбор. В одну строку с прокруткой, а не переносом на три. */}
        <div className="-mx-4 mb-3 flex gap-2 overflow-x-auto px-4 pb-1 [scrollbar-width:none]">
          <Chip
            active={state.status === null}
            label="Все"
            count={stats ? stats.totals.orders : null}
            onClick={() => onFilter({ status: null })}
          />
          {STATUS_CHIPS.map((status) => (
            <Chip
              key={status}
              active={state.status === status}
              label={STATUS[status].label}
              count={stats ? (stats.by_status[status] ?? 0) : null}
              onClick={() => onFilter({ status: state.status === status ? null : status })}
            />
          ))}
        </div>

        <BottomSheet
          open={open}
          onClose={() => setOpen(false)}
          title="Фильтры"
          footer={
            <div className="flex gap-2.5">
              {dirty ? (
                <button
                  type="button"
                  onClick={() => {
                    onReset();
                    setOpen(false);
                  }}
                  className="h-12 flex-1 rounded-lg border border-neutral-border bg-white text-[15px] font-bold text-neutral-text"
                >
                  Сбросить
                </button>
              ) : null}
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="h-12 flex-1 rounded-lg bg-primary text-[15px] font-bold text-white"
              >
                Готово
              </button>
            </div>
          }
        >
          <div className="flex flex-col gap-4">
            <CompanyPicker
              selectedId={state.companyId}
              selectedName={companyName}
              includeTest={state.includeTest}
              onPick={(company: AdminOrdersCompanyRow | null) =>
                onFilter({ company: company ? company.id : null })
              }
            />
            <FilterSelect
              label="Стадия"
              value={state.active === null ? "" : state.active ? "1" : "0"}
              options={STAGES}
              anyLabel="все"
              onChange={(value) => onFilter({ active: value || null })}
            />
            <FilterSelect
              label="Тип"
              value={state.type ?? ""}
              options={TYPES}
              anyLabel="любой"
              onChange={(value) => onFilter({ type: value || null })}
            />
            <FilterSelect
              label="Сначала"
              value={state.sort}
              options={SORTS}
              anyLabel={null}
              onChange={(value) => onFilter({ sort: value })}
            />
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <DateField
                label="Создан с"
                value={state.dateFrom}
                range={{ to: state.dateTo }}
                onChange={(value) => onFilter({ from: value })}
              />
              <DateField
                label="по"
                value={state.dateTo}
                range={{ from: state.dateFrom }}
                onChange={(value) => onFilter({ to: value })}
              />
            </div>
            <div className="flex flex-col gap-3">
              <Toggle
                checked={state.overdueCallback}
                label="Только просроченный перезвон"
                onChange={(checked) => onFilter({ overdue: checked })}
              />
              <Toggle
                checked={state.stuck}
                label="Только висящие больше суток"
                onChange={(checked) => onFilter({ stuck: checked })}
              />
              <Toggle
                checked={state.includeTest}
                label="Показывать нагрузочные (k6)"
                onChange={(checked) => onFilter({ test: checked })}
              />
            </div>
          </div>
        </BottomSheet>
      </>
    );
  }

  return (
    <div className="mb-4 flex flex-col gap-3 rounded-xl border border-neutral-border bg-white p-4">
      <div className="flex flex-wrap items-center gap-2">
        <SearchField value={state.q} onSubmit={(q) => onFilter({ q: q || null })} />

        <CompanyPicker
          selectedId={state.companyId}
          selectedName={companyName}
          includeTest={state.includeTest}
          onPick={(company: AdminOrdersCompanyRow | null) =>
            onFilter({ company: company ? company.id : null })
          }
        />

        <FilterSelect
          label="Стадия"
          value={state.active === null ? "" : state.active ? "1" : "0"}
          options={STAGES}
          anyLabel="все"
          onChange={(value) => onFilter({ active: value || null })}
        />

        <FilterSelect
          label="Тип"
          value={state.type ?? ""}
          options={TYPES}
          anyLabel="любой"
          onChange={(value) => onFilter({ type: value || null })}
        />

        <FilterSelect
          label="Сначала"
          value={state.sort}
          options={SORTS}
          anyLabel={null}
          onChange={(value) => onFilter({ sort: value })}
        />

        {dirty ? (
          <button
            type="button"
            onClick={onReset}
            className="inline-flex h-10 items-center gap-1.5 rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text outline-none transition-colors hover:bg-gray-50 focus-visible:border-primary focus-visible:ring-2 focus-visible:ring-primary/25"
          >
            <Icon name="close" className="text-lg" />
            Сбросить
          </button>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Chip
          active={state.status === null}
          label="Все статусы"
          count={stats ? stats.totals.orders : null}
          onClick={() => onFilter({ status: null })}
        />
        {STATUS_CHIPS.map((status) => (
          <Chip
            key={status}
            active={state.status === status}
            label={STATUS[status].label}
            count={stats ? (stats.by_status[status] ?? 0) : null}
            onClick={() => onFilter({ status: state.status === status ? null : status })}
          />
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-neutral-border/60 pt-3">
        <DateField
          label="Создан с"
          value={state.dateFrom}
          range={{ to: state.dateTo }}
          onChange={(value) => onFilter({ from: value })}
        />
        <DateField
          label="по"
          value={state.dateTo}
          range={{ from: state.dateFrom }}
          onChange={(value) => onFilter({ to: value })}
        />

        <Toggle
          checked={state.overdueCallback}
          label="Только просроченный перезвон"
          onChange={(checked) => onFilter({ overdue: checked })}
        />

        {/* Ставится плиткой «Висят больше суток». Переключатель здесь — чтобы
            включённый отбор было видно и было чем его снять. */}
        <Toggle
          checked={state.stuck}
          label="Только висящие больше суток"
          onChange={(checked) => onFilter({ stuck: checked })}
        />

        {/* Нагрузочные заказы создаёт k6, и в ленте площадки они читаются как
            настоящие продажи. Поэтому по умолчанию их нет, а включаются они
            здесь, где видно, что включены. */}
        <Toggle
          checked={state.includeTest}
          label="Показывать нагрузочные (k6)"
          onChange={(checked) => onFilter({ test: checked })}
        />
      </div>
    </div>
  );
}

/**
 * Строка поиска.
 *
 * Держит свой текст, а не читает его из адреса на каждый символ: иначе курсор
 * прыгал бы в конец на каждом обновлении адреса. Внешнее значение подхватывается
 * только когда оно правда изменилось не здесь — сброс фильтров, переход по
 * ссылке.
 */
function SearchField({ value, onSubmit }: { value: string; onSubmit: (value: string) => void }) {
  const [text, setText] = useState(value);
  const applied = useRef(value);

  useEffect(() => {
    if (value === applied.current) return;
    applied.current = value;
    setText(value);
  }, [value]);

  useEffect(() => {
    if (text === applied.current) return;
    const timer = setTimeout(() => {
      applied.current = text;
      onSubmit(text.trim());
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [text, onSubmit]);

  return (
    <label className="relative min-w-0 flex-1 md:min-w-[16rem]">
      <Icon
        name="search"
        className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-lg text-neutral-text-secondary"
      />
      <input
        type="search"
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== "Enter") return;
          applied.current = text;
          onSubmit(text.trim());
        }}
        placeholder="№ у компании, #id, имя, телефон, компания или адрес"
        aria-label="Поиск заказов"
        className="h-10 w-full rounded-lg border border-neutral-border bg-white pl-10 pr-3 text-sm text-neutral-text outline-none focus:border-primary"
      />
    </label>
  );
}

function Chip({
  active,
  label,
  count,
  onClick,
}: {
  active: boolean;
  label: string;
  /** `null` — сводка ещё не приехала. Ноль на её месте был бы неправдой. */
  count: number | null;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-3 py-1.5 text-[13px] font-bold outline-none transition-colors focus-visible:ring-2 focus-visible:ring-primary/25 ${
        active
          ? "border-primary bg-primary text-white"
          : "border-neutral-border bg-white text-neutral-text hover:bg-gray-50"
      }`}
    >
      {label}
      {count === null ? null : (
        <span className={active ? "text-white/80" : "text-neutral-text-secondary"}>
          {num(count)}
        </span>
      )}
    </button>
  );
}

function DateField({
  label,
  value,
  range,
  onChange,
}: {
  label: string;
  value: string | null;
  range: { from?: string | null; to?: string | null };
  onChange: (value: string | null) => void;
}) {
  return (
    <div className="inline-flex items-center gap-2 text-[13px] text-neutral-text-secondary">
      {label}
      <CalendarField
        tone="compact"
        value={value ?? ""}
        range={range}
        clearable
        placeholder="дата"
        ariaLabel={label === "по" ? "Создан по" : label}
        onChange={(next) => onChange(next || null)}
        className="h-9"
        wrapperClassName="w-40"
      />
    </div>
  );
}

function Toggle({
  checked,
  label,
  onChange,
}: {
  checked: boolean;
  label: string;
  onChange: (checked: boolean) => void;
}) {
  // `checked` приходит из адреса, а `router.replace` применяется переходом, не
  // сразу. Управляемый чекбокс до того откатывался бы в прежнее положение:
  // галочка мигала, и Playwright читал это как «клик не сработал». Нажатое
  // показывается сразу, а адрес, когда доедет, подтверждает его.
  const [shown, setShown] = useState(checked);
  useEffect(() => setShown(checked), [checked]);

  return (
    <label className="inline-flex min-h-11 cursor-pointer items-center gap-2 text-[13px] font-bold text-neutral-text md:min-h-0">
      <input
        type="checkbox"
        checked={shown}
        onChange={(event) => {
          setShown(event.target.checked);
          onChange(event.target.checked);
        }}
        className="size-4 accent-primary"
      />
      {label}
    </label>
  );
}
