"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";

import { AdminPage } from "@/components/admin/AdminPage";
import { Icon } from "@/components/icons";
import {
  PAGE_SIZE,
  fetchAdminOrder,
  fetchAdminOrders,
  fetchAdminOrdersStats,
  type AdminOrderRow,
  type AdminOrdersQuery,
  type AdminOrdersStats,
} from "@/lib/admin-orders";
import { num, plural } from "@/lib/format";
import type { OrderDetail } from "@/lib/orders";

import "@/app/orders.css";

import { FilterBar } from "./FilterBar";
import { OrderSheet } from "./OrderSheet";
import { OrdersList, OrdersSkeleton } from "./OrdersList";
import { StatsBand } from "./StatsBand";
import { FILTER_KEYS, hasFilters, patchQuery, readState, requestQuery, type FilterValue } from "./filters";

/**
 * Заказы площадки — /admin/orders.
 *
 * Экран отвечает на три вопроса, и порядок блоков — это их порядок. «Сколько у
 * нас заказов и растёт ли это» — сводка сверху. «Где сейчас затык» — плитки
 * внимания, каждая ставит свой отбор. «Вот этот конкретный заказ» — лента и
 * карточка.
 *
 * Данные грузятся в браузере, а не на сервере: отбор переключают постоянно, и
 * первый такой поход встал бы перед TTFB ради страницы, которую тут же
 * перезапросят. Та же причина, что у /admin/activity и /admin/app-feedback.
 *
 * Сводка и лента — два независимых запроса, и это намеренно. Сводка считает
 * агрегаты по всей таблице заказов и медленнее ленты; связав их, мы задержали
 * бы список ради чисел над ним. Отказ сводки лентой тоже не считается: числа
 * сверху заменяются одной строкой, список остаётся.
 *
 * **Раздел только читает.** Статус, состав и сроки заказа меняет компания в
 * своём кабинете: у каждого такого действия есть автор, и он пишется в историю
 * заказа. Админская правка легла бы туда без автора, поэтому ручек для неё нет
 * вовсе, и кнопок здесь нет не потому, что их не нарисовали.
 *
 * Стили заказа (`orders.css`) подключены ради бейджей статуса и ленты истории:
 * и то и другое берётся у кабинета целиком, чтобы один заказ не выглядел на
 * двух экранах по-разному.
 */

export function OrdersAdminClient() {
  const router = useRouter();
  const searchParams = useSearchParams();

  // Строка адреса целиком — зависимость загрузки. Разобранный объект
  // пересоздаётся на каждый рендер и в зависимостях дал бы бесконечный цикл.
  const query = searchParams.toString();
  const state = useMemo(() => readState(query), [query]);

  const [rows, setRows] = useState<AdminOrderRow[]>([]);
  const [total, setTotal] = useState(0);
  const [pages, setPages] = useState(1);
  const [listState, setListState] = useState<"loading" | "ready" | "error">("loading");
  const [listError, setListError] = useState("");

  const [stats, setStats] = useState<AdminOrdersStats | null>(null);
  const [statsLoading, setStatsLoading] = useState(true);
  const [statsFailed, setStatsFailed] = useState(false);

  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [orderLoading, setOrderLoading] = useState(false);
  const [orderError, setOrderError] = useState("");

  // Гонка ответов: отбор переключается быстрее сети, и ответ на прошлый запрос,
  // придя вторым, перезаписал бы текущий список.
  const listRequest = useRef(0);
  const statsRequest = useRef(0);
  const orderRequest = useRef(0);
  /** Ручная перезагрузка: меняется по кнопке «Обновить» и перезапускает оба запроса. */
  const [reloadToken, setReloadToken] = useState(0);

  /**
   * Отбор ленты — строкой, а не объектом, и зависимость загрузки именно она.
   *
   * Объект пересоздаётся вместе с `state` на каждую правку адреса, а адрес
   * меняют и вещи, к ленте отношения не имеющие: окно сводки и открытая
   * карточка. По объекту список перезапрашивался бы на каждое открытие заказа
   * и на каждое переключение периода — тот же запрос за тем же ответом.
   */
  const listKey = useMemo(() => JSON.stringify(requestQuery(state)), [state]);

  useEffect(() => {
    const id = (listRequest.current += 1);
    const controller = new AbortController();
    setListState("loading");
    fetchAdminOrders(JSON.parse(listKey) as AdminOrdersQuery, controller.signal)
      .then((page) => {
        if (id !== listRequest.current) return;
        setRows(page.items);
        setTotal(page.total);
        setPages(page.pages);
        setListState("ready");
      })
      .catch((e: unknown) => {
        if (id !== listRequest.current || controller.signal.aborted) return;
        setListError(e instanceof Error ? e.message : "Не удалось загрузить заказы.");
        setListState("error");
      });
    return () => controller.abort();
  }, [listKey, reloadToken]);

  // Сводка зависит только от окна и от того, считаем ли нагрузочные заказы.
  // Отбор ленты на неё не влияет: её вопрос — «сколько у нас всего», а не
  // «сколько нашлось по этому фильтру».
  useEffect(() => {
    const id = (statsRequest.current += 1);
    const controller = new AbortController();
    setStatsLoading(true);
    fetchAdminOrdersStats(
      { days: state.days, include_test: state.includeTest },
      controller.signal,
    )
      .then((data) => {
        if (id !== statsRequest.current) return;
        setStats(data);
        setStatsFailed(false);
      })
      .catch(() => {
        if (id !== statsRequest.current || controller.signal.aborted) return;
        setStatsFailed(true);
      })
      .finally(() => {
        if (id === statsRequest.current) setStatsLoading(false);
      });
    return () => controller.abort();
  }, [state.days, state.includeTest, reloadToken]);

  useEffect(() => {
    if (state.openOrder === null) {
      setOrder(null);
      setOrderError("");
      return;
    }
    const id = (orderRequest.current += 1);
    const controller = new AbortController();
    setOrderLoading(true);
    setOrderError("");
    fetchAdminOrder(state.openOrder, controller.signal)
      .then((data) => {
        if (id !== orderRequest.current) return;
        setOrder(data);
      })
      .catch((e: unknown) => {
        if (id !== orderRequest.current || controller.signal.aborted) return;
        setOrder(null);
        setOrderError(e instanceof Error ? e.message : "Не удалось загрузить заказ.");
      })
      .finally(() => {
        if (id === orderRequest.current) setOrderLoading(false);
      });
    return () => controller.abort();
  }, [state.openOrder, reloadToken]);

  const setFilters = useCallback(
    (patch: Record<string, FilterValue>) => {
      const next = patchQuery(query, patch);
      router.replace(next ? `/admin/orders?${next}` : "/admin/orders", { scroll: false });
    },
    [query, router],
  );

  const resetFilters = useCallback(() => {
    const params = new URLSearchParams(query);
    for (const key of FILTER_KEYS) params.delete(key);
    const next = params.toString();
    router.replace(next ? `/admin/orders?${next}` : "/admin/orders", { scroll: false });
  }, [query, router]);

  /**
   * Имя выбранной компании берём из текущей выдачи, а не запрашиваем отдельно.
   * Строк с этой компанией в отфильтрованном списке не может не быть — фильтр
   * по ней и стоит; пустая выдача (например, вместе с другим условием) даёт
   * `null`, и кнопка честно показывает номер вместо выдуманного имени.
   */
  const companyName =
    state.companyId === null
      ? null
      : (rows.find((row) => row.company?.id === state.companyId)?.company?.name ?? null);

  const dirty = hasFilters(state);
  const from = total === 0 ? 0 : (state.page - 1) * PAGE_SIZE + 1;
  const to = Math.min(state.page * PAGE_SIZE, total);

  return (
    <AdminPage
      width="full"
      title="Заказы"
      description="Все заказы площадки: чьи, в каком статусе и где застряли. Менять их может только компания в своём кабинете."
      actions={
        <button
          type="button"
          onClick={() => setReloadToken((value) => value + 1)}
          className="inline-flex h-10 shrink-0 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
        >
          <Icon name="refresh" className="text-lg" />
          Обновить
        </button>
      }
    >
      <StatsBand
        stats={stats}
        loading={statsLoading}
        failed={statsFailed}
        days={state.days}
        onDaysChange={(days) => setFilters({ days })}
        onFilter={setFilters}
        activeCompanyId={state.companyId}
        onRetry={() => setReloadToken((value) => value + 1)}
      />

      <FilterBar
        state={state}
        stats={stats}
        companyName={companyName}
        dirty={dirty}
        onFilter={setFilters}
        onReset={resetFilters}
      />

      {listState === "loading" ? <OrdersSkeleton /> : null}

      {listState === "error" ? (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-neutral-border bg-white px-8 py-12 text-center">
          <Icon name="cloud_off" className="text-[34px] text-neutral-text-secondary" />
          <p className="text-sm font-medium text-neutral-text">{listError}</p>
          <button
            type="button"
            onClick={() => setReloadToken((value) => value + 1)}
            className="inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
          >
            <Icon name="refresh" className="text-lg" />
            Повторить
          </button>
        </div>
      ) : null}

      {listState === "ready" && rows.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-neutral-border bg-white px-8 py-12 text-center">
          <Icon name="inbox" className="text-[40px] text-neutral-text-secondary" />
          <p className="text-sm font-medium text-neutral-text">
            {dirty ? "По этому отбору заказов нет" : "Заказов пока нет"}
          </p>
          {dirty ? (
            <button
              type="button"
              onClick={resetFilters}
              className="mt-1 inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text hover:bg-gray-50"
            >
              <Icon name="close" className="text-lg" />
              Сбросить отбор
            </button>
          ) : (
            <p className="max-w-md text-sm text-neutral-text-secondary">
              Сюда попадают заказы, которые покупатели оформляют в приложении.
            </p>
          )}
        </div>
      ) : null}

      {listState === "ready" && rows.length > 0 ? (
        <>
          <OrdersList
            rows={rows}
            openOrderId={state.openOrder}
            onOpen={(id) => setFilters({ order: id })}
            onPickCompany={(companyId) => setFilters({ company: companyId })}
            sort={state.sort}
            onSort={(sort) => setFilters({ sort })}
          />

          <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-neutral-text-secondary">
              {`${num(from)}–${num(to)} из ${plural(total, "заказа", "заказов", "заказов")}`}
            </p>
            <div className="flex items-center gap-2">
              <PageButton
                icon="chevron_left"
                label="Назад"
                disabled={state.page <= 1}
                onClick={() => setFilters({ page: state.page - 1 })}
              />
              <span className="text-sm font-bold text-neutral-text">
                {num(state.page)} / {num(pages)}
              </span>
              <PageButton
                icon="chevron_right"
                label="Вперёд"
                disabled={state.page >= pages}
                onClick={() => setFilters({ page: state.page + 1 })}
              />
            </div>
          </div>
        </>
      ) : null}

      <OrderSheet
        open={state.openOrder !== null}
        orderId={state.openOrder}
        order={order}
        loading={orderLoading}
        error={orderError}
        onClose={() => setFilters({ order: null })}
        onRetry={() => setReloadToken((value) => value + 1)}
      />
    </AdminPage>
  );
}

function PageButton({
  icon,
  label,
  disabled,
  onClick,
}: {
  icon: "chevron_left" | "chevron_right";
  label: string;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      className="inline-flex size-10 items-center justify-center rounded-lg border border-neutral-border bg-white text-neutral-text transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
    >
      <Icon name={icon} className="text-lg" />
    </button>
  );
}
