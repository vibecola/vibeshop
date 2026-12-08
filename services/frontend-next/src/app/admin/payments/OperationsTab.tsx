"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { oneOf, pageParam, useUrlQuery } from "@/components/admin/useUrlQuery";

import { FilterField, FiltersButton, FiltersSheet } from "@/components/admin/FiltersSheet";
import { Pagination } from "@/components/cabinet/Pagination";
import { usePhone } from "@/components/cabinet/usePhone";
import { DateField } from "@/components/ui/DateField";
import {
  accountName,
  EMPTY_FILTERS,
  fetchOperations,
  opLabel,
  orderNumbers,
  PAGE_SIZE,
  PaymentsLocked,
  PROVIDER_LABELS,
  relativeTime,
  statusChip,
  statusLabel,
  type AdminOperationItem,
  type Direction,
  type OperationKind,
  type OperationsFilters,
  type OperationStatus,
} from "@/lib/admin-payments";
import { formatMoscow, moneyExact, num, pluralWord } from "@/lib/format";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Лента операций: пополнения через эквайринг и внутренние списания по балансу.
 *
 * Баланс аккаунта в строке не показывается намеренно: снимка на момент
 * операции в базе нет, а текущий баланс повторялся бы во всех строках одного
 * аккаунта. Он есть в карточке, вместе с книгой и расхождением.
 *
 * Строка одна на любую ширину и переносится сама. Таблицы здесь нет: колонок
 * шесть, и на телефоне они всё равно превращались бы в тот же перенос.
 *
 * На телефоне снаружи остаётся только поиск: три направления, пять статусов,
 * флажок и две даты занимали полтора экрана, и лента начиналась под ними. Всё
 * это уезжает в общую шторку `FiltersSheet` с теми же контролами и тем же
 * состоянием, а что отобрано, видно и при закрытой шторке — чипами под поиском.
 * Дерево другое, а не спрятанное стилями: две копии одних контролов означали бы
 * два поля на одно значение.
 */

type Props = {
  onOpen: (kind: OperationKind, id: number) => void;
  onLocked: (message: string) => void;
  /** Меняется, когда данные могли устареть: опрос банка зачислил платёж, баланс синхронизировали. */
  reloadKey: number;
};

type State = "loading" | "ready" | "error";

const DIRECTIONS: ReadonlyArray<{ value: "" | Direction; label: string }> = [
  { value: "", label: "Все операции" },
  { value: "credit", label: "Пополнения" },
  { value: "debit", label: "Списания" },
];

const STATUSES: ReadonlyArray<{ value: "" | OperationStatus; label: string }> = [
  { value: "", label: "Все" },
  { value: "pending", label: "В ожидании" },
  // «Успешно», а не «Оплачен»: фильтр общий для пополнений и списаний.
  { value: "succeeded", label: "Успешно" },
  { value: "failed", label: "Отказ" },
  { value: "expired", label: "Истёк" },
];

/** Один активный отбор из шторки: подпись чипа и что снимает его крестик. */
type ActiveChip = { key: string; label: string; patch: Partial<OperationsFilters> };

/**
 * Активные отборы шторки — то, что на кнопке считается, а под поиском стоит
 * чипами. Один список на оба места: разойдясь, число на кнопке и чипы под
 * ней рассказывали бы про разный отбор. Поиск сюда не входит: он стоит снаружи
 * и виден сам.
 */
function activeChips(filters: OperationsFilters): ActiveChip[] {
  const chips: ActiveChip[] = [];
  if (filters.direction) {
    const label = DIRECTIONS.find((item) => item.value === filters.direction)?.label ?? "";
    chips.push({ key: "direction", label, patch: { direction: "" } });
  }
  if (filters.status) {
    const label = STATUSES.find((item) => item.value === filters.status)?.label ?? "";
    chips.push({ key: "status", label, patch: { status: "" } });
  }
  if (filters.errorsOnly) {
    chips.push({ key: "errors", label: "Только с ошибками", patch: { errorsOnly: false } });
  }
  if (filters.dateFrom) {
    chips.push({ key: "from", label: `С ${fmtIsoDate(filters.dateFrom)}`, patch: { dateFrom: "" } });
  }
  if (filters.dateTo) {
    chips.push({ key: "to", label: `По ${fmtIsoDate(filters.dateTo)}`, patch: { dateTo: "" } });
  }
  return chips;
}

/** «2026-09-01» → «01.09.2026»: в чипе дата стоит без календаря и читается по-русски. */
function fmtIsoDate(value: string): string {
  const [year, month, day] = value.split("-");
  return `${day}.${month}.${year}`;
}

/** Что снимает «Сбросить» в шторке: всё, кроме поиска. */
const SHEET_RESET: Partial<OperationsFilters> = {
  direction: "",
  status: "",
  errorsOnly: false,
  dateFrom: "",
  dateTo: "",
};

/** Отбор в адресе: поиск, направление, статус, только с ошибками, даты, страница. */
const CODEC = {
  parse: (params: URLSearchParams): OperationsFilters => ({
    search: params.get("q") ?? "",
    direction: oneOf(params, "direction", ["", "credit", "debit"] as const),
    status: oneOf(params, "status", ["", "pending", "succeeded", "failed", "expired"] as const),
    errorsOnly: params.get("errors") === "1",
    dateFrom: params.get("from") ?? "",
    dateTo: params.get("to") ?? "",
    page: pageParam(params),
  }),
  serialize: (state: OperationsFilters) => ({
    q: state.search,
    direction: state.direction,
    status: state.status,
    errors: state.errorsOnly ? "1" : null,
    from: state.dateFrom,
    to: state.dateTo,
    page: state.page > 1 ? state.page : null,
  }),
};

export function OperationsTab({ onOpen, onLocked, reloadKey }: Props) {
  const phone = usePhone();
  const [sheetOpen, setSheetOpen] = useState(false);
  const [filters, setFilters] = useUrlQuery(CODEC);
  /** Что набрано в поле: в фильтры уезжает с задержкой, иначе запрос на каждую букву. */
  const [searchDraft, setSearchDraft] = useState(filters.search);
  const pushedSearch = useRef(filters.search);
  useEffect(() => {
    if (filters.search !== pushedSearch.current) {
      pushedSearch.current = filters.search;
      setSearchDraft(filters.search);
    }
  }, [filters.search]);
  const [state, setState] = useState<State>("loading");
  const [items, setItems] = useState<AdminOperationItem[]>([]);
  const [total, setTotal] = useState(0);

  useEffect(() => {
    const timer = setTimeout(() => {
      const search = searchDraft.trim();
      pushedSearch.current = search;
      setFilters((prev) => (prev.search === search ? prev : { ...prev, search, page: 1 }));
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchDraft, setFilters]);

  const load = useCallback(async () => {
    setState("loading");
    try {
      const data = await fetchOperations(filters);
      setItems(data.items);
      setTotal(data.total);
      setState("ready");
    } catch (e) {
      if (e instanceof PaymentsLocked) {
        onLocked(e.message);
        return;
      }
      setState("error");
    }
  }, [filters, onLocked]);

  useEffect(() => {
    void load();
  }, [load, reloadKey]);

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const patch = useCallback(
    (next: Partial<OperationsFilters>) => {
      setFilters((prev) => ({ ...prev, ...next, page: next.page ?? 1 }));
    },
    [setFilters],
  );

  const reset = useCallback(() => {
    setSearchDraft("");
    pushedSearch.current = "";
    setFilters(EMPTY_FILTERS);
  }, [setFilters]);

  const chips = activeChips(filters);

  const search = (
    <div className="relative min-w-0 flex-1">
      <span className="material-symbols-outlined absolute left-3 top-1/2 -translate-y-1/2 text-xl text-gray-400">
        search
      </span>
      <input
        type="search"
        value={searchDraft}
        onChange={(event) => setSearchDraft(event.target.value)}
        placeholder={
          phone
            ? "Номер, почта, ФИО, ошибка"
            : "Поиск: topup-7, TXN-754, ACC-1, почта, ФИО, номер платежа в банке, текст ошибки"
        }
        aria-label="Поиск по операциям"
        className={`w-full rounded-lg bg-[#f0f2f4] pl-10 pr-4 text-sm text-neutral-text outline-none transition-colors focus:bg-white focus:ring-2 focus:ring-primary ${
          phone ? "h-11" : "py-2.5"
        }`}
      />
    </div>
  );

  const directionPills = (
    <PillGroup
      options={DIRECTIONS}
      value={filters.direction}
      stretch={phone}
      onChange={(value) => patch({ direction: value })}
    />
  );

  const statusPills = (
    <PillGroup
      options={STATUSES}
      value={filters.status}
      stretch={phone}
      onChange={(value) => patch({ status: value })}
    />
  );

  const errorsToggle = (
    <button
      type="button"
      aria-pressed={filters.errorsOnly}
      onClick={() => patch({ errorsOnly: !filters.errorsOnly })}
      className={`inline-flex items-center gap-1.5 rounded-lg border px-3 text-[13px] font-semibold transition-colors ${
        phone ? "h-11 w-full" : "py-2"
      } ${
        filters.errorsOnly
          ? "border-red-200 bg-red-50 text-red-600"
          : "border-neutral-border bg-white text-neutral-text-secondary"
      }`}
    >
      <span className="material-symbols-outlined text-base">error_outline</span>
      Только с ошибками
    </button>
  );

  const dateClass = phone ? "h-11" : "h-[38px]";
  const dateWrapper = phone ? "min-w-0" : "w-40";
  const dateFrom = (
    <DateField
      tone="compact"
      value={filters.dateFrom}
      range={{ to: filters.dateTo }}
      clearable
      placeholder="с"
      ariaLabel="Период с"
      onChange={(dateFrom) => patch({ dateFrom })}
      className={dateClass}
      wrapperClassName={dateWrapper}
    />
  );
  const dateTo = (
    <DateField
      tone="compact"
      value={filters.dateTo}
      range={{ from: filters.dateFrom }}
      clearable
      placeholder="по"
      ariaLabel="Период по"
      onChange={(dateTo) => patch({ dateTo })}
      className={dateClass}
      wrapperClassName={dateWrapper}
    />
  );

  return (
    <div className="flex flex-col gap-4">
      {phone ? (
        <div className="flex flex-col gap-3">
          <div className="flex items-center gap-2">
            {search}
            <FiltersButton count={chips.length} onClick={() => setSheetOpen(true)} />
          </div>

          {chips.length ? (
            <div className="flex flex-wrap items-center gap-2">
              {chips.map((chip) => (
                <button
                  key={chip.key}
                  type="button"
                  onClick={() => patch(chip.patch)}
                  aria-label={`Снять отбор: ${chip.label}`}
                  className="inline-flex h-9 max-w-full items-center gap-1 rounded-full border border-primary bg-primary/[0.06] pl-3 pr-2 text-[13px] font-bold text-primary"
                >
                  <span className="truncate">{chip.label}</span>
                  <span className="material-symbols-outlined shrink-0 text-lg">close</span>
                </button>
              ))}
              <button
                type="button"
                onClick={reset}
                className="inline-flex h-9 items-center px-2 text-[13px] font-bold text-neutral-text-secondary"
              >
                Сбросить всё
              </button>
            </div>
          ) : null}

          <FiltersSheet
            open={sheetOpen}
            onClose={() => setSheetOpen(false)}
            count={chips.length}
            onReset={() => patch(SHEET_RESET)}
          >
            <FilterField label="Направление">{directionPills}</FilterField>
            <FilterField label="Статус">{statusPills}</FilterField>
            {errorsToggle}
            <FilterField label="Период">
              <div className="grid grid-cols-2 gap-2">
                {dateFrom}
                {dateTo}
              </div>
            </FilterField>
          </FiltersSheet>
        </div>
      ) : (
        <div className="flex flex-col gap-3.5 rounded-xl border border-neutral-border bg-white p-4 shadow-sm">
          {search}

          <div className="flex flex-wrap items-center gap-2.5">
            {directionPills}
            {statusPills}
            {errorsToggle}

            <div className="flex flex-wrap items-center gap-1.5 sm:ml-auto">
              <span className="text-xs font-semibold text-neutral-text-secondary">Период</span>
              {dateFrom}
              <span className="text-gray-400">по</span>
              {dateTo}
              <button
                type="button"
                onClick={reset}
                className="inline-flex items-center gap-1 rounded-lg border border-neutral-border bg-white px-3 py-2 text-[13px] font-semibold text-neutral-text-secondary transition-colors hover:bg-gray-50 hover:text-neutral-text"
              >
                <span className="material-symbols-outlined text-base">filter_alt_off</span>
                Сбросить
              </button>
            </div>
          </div>
        </div>
      )}

      {state === "ready" ? (
        <p className="text-[13px] text-neutral-text-secondary">
          Найдено: <span className="font-bold text-neutral-text">{num(total)}</span>{" "}
          {pluralWord(total, "операция", "операции", "операций")} · новые сверху
        </p>
      ) : null}

      {state === "loading" ? (
        <div className="flex flex-col gap-3 rounded-xl border border-neutral-border bg-white p-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-12 animate-pulse rounded bg-gray-100" />
          ))}
        </div>
      ) : null}

      {state === "error" ? (
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-neutral-border bg-white px-5 py-14 text-center">
          <span className="material-symbols-outlined text-[52px] text-error-text">cloud_off</span>
          <p className="text-base font-bold text-neutral-text">Не удалось загрузить операции</p>
          <button
            type="button"
            onClick={() => void load()}
            className="text-sm font-bold text-primary transition-colors hover:text-primary-dark"
          >
            Повторить
          </button>
        </div>
      ) : null}

      {state === "ready" && items.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-neutral-border bg-white px-5 py-14 text-center">
          <span className="material-symbols-outlined text-[52px] text-gray-300">search_off</span>
          <div>
            <p className="text-base font-bold text-neutral-text">Ничего не найдено</p>
            <p className="mt-1 text-sm text-neutral-text-secondary">
              Попробуйте изменить запрос или сбросить фильтры.
            </p>
          </div>
          <button
            type="button"
            onClick={reset}
            className="text-sm font-bold text-primary transition-colors hover:text-primary-dark"
          >
            Сбросить фильтры
          </button>
        </div>
      ) : null}

      {state === "ready" && items.length > 0 ? (
        <ul className="overflow-hidden rounded-xl border border-neutral-border bg-white shadow-sm">
          {items.map((op) => (
            <OperationRow key={`${op.kind}-${op.id}`} op={op} phone={phone} onOpen={onOpen} />
          ))}
        </ul>
      ) : null}

      {state === "ready" ? (
        <Pagination
          page={filters.page}
          totalPages={totalPages}
          onChange={(page) => setFilters((prev) => ({ ...prev, page }))}
          className=""
        />
      ) : null}
    </div>
  );
}

function PillGroup<T extends string>({
  options,
  value,
  stretch = false,
  onChange,
}: {
  options: ReadonlyArray<{ value: T; label: string }>;
  value: T;
  /** В шторке группа занимает всю ширину, а пилюли делят её поровну: так их проще нажать пальцем. */
  stretch?: boolean;
  onChange: (value: T) => void;
}) {
  return (
    <div className={`flex-wrap gap-1 rounded-lg bg-[#f0f2f4] p-1 ${stretch ? "flex" : "inline-flex"}`}>
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={option.value || "all"}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(option.value)}
            className={`rounded-md px-3.5 py-2 text-[13px] transition-colors ${
              stretch ? "min-h-10 flex-1" : ""
            } ${
              active
                ? "bg-white font-bold text-primary shadow-sm"
                : "font-semibold text-neutral-text-secondary"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

/**
 * Строка ленты.
 *
 * Время печатается точное и относительное сразу: первое нужно для сверки с
 * кабинетом эквайринга, второе — чтобы глазами находить залежавшееся.
 */
function OperationRow({
  op,
  phone,
  onOpen,
}: {
  op: AdminOperationItem;
  phone: boolean;
  onOpen: (kind: OperationKind, id: number) => void;
}) {
  const debit = op.direction === "debit";
  const sign = debit ? "−" : "+";

  const status = (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-bold ${statusChip(op)}`}
    >
      <span className="size-1.5 rounded-full bg-current" />
      {statusLabel(op)}
    </span>
  );

  // На телефоне первой стоит сумма, а не номер: за ней сюда и приходят, а
  // номер вместе с датой и банком читается ниже одной строкой. Ошибка
  // переносится, а не режется: обрезанная «Недостаточно ср…» ничего не говорит.
  if (phone) {
    const meta = [
      formatMoscow(op.created_at),
      op.provider ? (PROVIDER_LABELS[op.provider] ?? op.provider) : null,
      orderNumbers(op).join(", ") || opLabel(op),
    ].filter(Boolean);
    return (
      <li className="border-b border-neutral-border/60 last:border-0">
        <button
          type="button"
          onClick={() => onOpen(op.kind, op.id)}
          className="flex min-h-11 w-full flex-col gap-1 px-4 py-3 text-left transition-colors active:bg-gray-50"
        >
          <span className="flex w-full items-center justify-between gap-2">
            <span
              className={`min-w-0 truncate text-[15px] font-bold tabular-nums ${
                debit ? "text-amber-700" : "text-neutral-text"
              }`}
            >
              {sign} {moneyExact(op.amount)}
            </span>
            <span className="shrink-0">{status}</span>
          </span>
          <span className="flex w-full min-w-0 items-center gap-2">
            <span className="min-w-0 truncate text-sm font-semibold text-neutral-text">
              {accountName(op.account)}
            </span>
            {op.account?.deleted ? (
              <span className="shrink-0 rounded-full border border-red-200 bg-red-50 px-1.5 text-[11px] font-bold text-red-700">
                удалён
              </span>
            ) : null}
          </span>
          <span className="w-full break-words text-xs text-gray-400">{meta.join(" · ")}</span>
          {op.error_message ? (
            <span className="line-clamp-2 w-full break-words text-xs text-error-text">
              {op.error_message}
            </span>
          ) : null}
        </button>
      </li>
    );
  }

  return (
    <li className="border-b border-neutral-border/60 last:border-0">
      <button
        type="button"
        onClick={() => onOpen(op.kind, op.id)}
        className="flex w-full flex-col items-start gap-2 px-4 py-3.5 text-left transition-colors hover:bg-gray-50 md:flex-row md:items-center md:gap-0"
      >
        <span className="shrink-0 font-mono text-[13px] font-bold text-neutral-text md:w-28">
          {opLabel(op)}
        </span>

        <span className="flex min-w-0 flex-1 flex-col gap-1 md:pr-3">
          <span className="truncate text-sm font-semibold text-neutral-text">
            {accountName(op.account)}
          </span>
          <span className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[11px] text-gray-400">
              ACC-{op.account ? op.account.id : "—"}
            </span>
            {debit ? (
              <span className="inline-flex items-center gap-0.5 rounded-full border border-amber-200 bg-amber-50 px-1.5 text-[11px] font-bold text-amber-700">
                <span className="material-symbols-outlined text-[13px]">arrow_outward</span>
                Списание
              </span>
            ) : (
              <span className="inline-flex items-center gap-0.5 rounded-full border border-emerald-200 bg-emerald-50 px-1.5 text-[11px] font-bold text-emerald-700">
                <span className="material-symbols-outlined text-[13px]">south_west</span>
                Пополнение
              </span>
            )}
            {op.account?.deleted ? (
              <span className="rounded-full border border-red-200 bg-red-50 px-1.5 text-[11px] font-bold text-red-700">
                аккаунт удалён
              </span>
            ) : null}
            {op.error_message ? (
              <span className="max-w-[280px] truncate text-xs text-error-text">
                {op.error_message}
              </span>
            ) : op.description ? (
              <span className="truncate text-xs text-gray-400">{op.description}</span>
            ) : null}
          </span>
        </span>

        <span className="flex shrink-0 flex-col gap-0.5 md:w-44">
          <span className="whitespace-nowrap text-[13px] text-neutral-text">
            {formatMoscow(op.created_at)}
          </span>
          <span className="whitespace-nowrap text-[11px] text-gray-400">
            {relativeTime(op.created_at)}
          </span>
        </span>

        <span className="shrink-0 md:w-32">{status}</span>

        <span
          className={`shrink-0 text-[15px] font-bold md:w-32 md:text-right ${
            debit ? "text-amber-700" : "text-neutral-text"
          }`}
        >
          {sign} {moneyExact(op.amount)}
        </span>

        <span className="hidden w-6 shrink-0 text-right md:block">
          <span className="material-symbols-outlined text-xl text-gray-300">chevron_right</span>
        </span>
      </button>
    </li>
  );
}
