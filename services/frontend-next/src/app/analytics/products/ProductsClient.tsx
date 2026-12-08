"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  DEFAULT_DAYS,
  INITIAL_SORT,
  PRODUCTS_PAGE_SIZE,
  SORTS,
  fetchProducts,
  type ProductRow,
  type Sort,
} from "@/lib/analytics";
import { Card } from "@/components/analytics/Card";
import { DetailHeader } from "@/components/analytics/DetailHeader";
import { ProductRows } from "@/components/analytics/ProductRows";
import { SortControl } from "@/components/analytics/SortControl";
import { StickyBar } from "@/components/analytics/StickyBar";
import { Unavailable, useFailureLog } from "@/components/analytics/States";
import { useAnalyticsScope } from "@/components/analytics/scope";
import { Icon } from "@/components/icons";
import { num } from "@/lib/format";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Все товары компании с числами.
 *
 * Отдельной страницей, а не длинной таблицей на сводной: сводная отвечает «как
 * дела вообще», и триста строк посреди неё этот ответ ломают.
 *
 * Две вещи здесь, которых нет во врезке. Поиск — потому что каталог не
 * пролистывают, в нём ищут конкретный товар; он идёт на сервер, потому что
 * искать надо по всему каталогу, а не по приехавшей странице. И сортировка «Не
 * показывались» — список товаров с нулём событий за период: этих строк в
 * аналитике нет по построению (она знает только то, что происходило), и
 * собирает их сервер, вычитая показанные из каталога.
 */

/**
 * Задержка перед походом за результатом поиска.
 *
 * Тот же порядок, что у счётчиков позиций в заказах: запрос на каждый символ —
 * это десяток лишних походов на слово, каждый из которых перебирает каталог, и
 * ни один из них человеку не нужен.
 */
const SEARCH_DEBOUNCE_MS = 400;

export function ProductsClient({
  companyId,
  initial,
}: {
  companyId: number;
  initial: { items: ProductRow[]; total: number; failed: boolean };
}) {
  const { basePath } = useAnalyticsScope();
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [sort, setSort] = useState<Sort>(INITIAL_SORT);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [items, setItems] = useState<ProductRow[]>(initial.items);
  const [total, setTotal] = useState(initial.total);
  const [failed, setFailed] = useState(initial.failed);
  const [busy, setBusy] = useState(false);
  const [more, setMore] = useState(false);
  const log = useFailureLog();

  // Первый прогон пропускаем: ровно этот список уже приехал с сервера.
  const skip = useRef(true);

  /**
   * Номер последнего запроса. Поиск меняется по ходу набора, и ответы могут
   * вернуться не в том порядке, в каком ушли: без этой отметки результат по
   * «дива» затирал бы результат по «диван», уже введённому.
   */
  const seq = useRef(0);

  const load = useCallback(
    async (nextDays: number, nextSort: Sort, nextSearch: string) => {
      const ticket = ++seq.current;
      setBusy(true);
      try {
        const data = await fetchProducts(companyId, nextDays, nextSort, {
          q: nextSearch,
        });
        if (ticket !== seq.current) return;
        setItems(data.items ?? []);
        setTotal(data.total ?? 0);
        setFailed(false);
        log.recovered();
      } catch (error) {
        if (ticket !== seq.current) return;
        log.failed(error);
        setFailed(true);
      } finally {
        if (ticket === seq.current) setBusy(false);
      }
    },
    [companyId, log],
  );

  /**
   * Следующая страница дописывается к уже показанной, а не заменяет её.
   *
   * Смещение считается по длине списка на экране, а не по числу нажатий: так
   * оно остаётся верным и после того, как список перезагрузили сортировкой.
   */
  const loadMore = useCallback(async () => {
    if (busy || more) return;
    const ticket = seq.current;
    setMore(true);
    try {
      const data = await fetchProducts(companyId, days, sort, {
        offset: items.length,
        q: search,
      });
      // За время похода успели сменить сортировку или запрос — дописывать
      // эту страницу уже некуда.
      if (ticket !== seq.current) return;
      setItems((current) => [...current, ...(data.items ?? [])]);
      setTotal(data.total ?? 0);
      log.recovered();
    } catch (error) {
      log.failed(error);
      setFailed(true);
    } finally {
      setMore(false);
    }
  }, [busy, more, companyId, days, sort, items.length, search, log]);

  // Набор текста от похода за ним отделён паузой; сам поход — в эффекте ниже,
  // общем для периода, сортировки и запроса.
  useEffect(() => {
    const timer = setTimeout(() => setSearch(query), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    if (skip.current) {
      skip.current = false;
      return;
    }
    void load(days, sort, search);
  }, [days, sort, search, load]);

  const hint = SORTS.find((option) => option.value === sort)?.hint ?? "";
  const searching = search.trim().length > 0;
  const hasMore = items.length < total;

  /**
   * Поиск и сортировка. На широком экране стоят внутри карточки под её
   * заголовком, на телефоне — в липкой полосе над ней, потому что каталог
   * длинный: уехав вверх вместе с карточкой, они заставляли бы возвращаться к
   * началу списка ради смены вопроса.
   */
  const controls = (
    <>
      <label className="relative block w-full md:max-w-[420px]">
        <span className="sr-only">Поиск по товарам</span>
        <Icon
          name="search"
          className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[20px] text-neutral-text-secondary"
        />
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Название или артикул"
          className="h-11 w-full rounded-[10px] border-[1.5px] border-neutral-border pl-10 pr-3 text-sm text-neutral-text outline-none transition-colors placeholder:text-neutral-text-secondary focus:border-primary"
        />
      </label>

      <SortControl
        ariaLabel="Сортировка товаров"
        options={SORTS}
        value={sort}
        onChange={setSort}
      />
    </>
  );

  return (
    <PageColumn>
      <DetailHeader
        backHref={`${basePath}#products`}
        backLabel="Вся аналитика"
        title="Все товары"
        subtitle={`${num(total)} в каталоге`}
        days={days}
        onDays={setDays}
      />

      {failed ? (
        <Unavailable onRetry={() => load(days, sort, search)} />
      ) : (
        <>
          {/* Полоса живёт снаружи карточки и только на телефоне: внутри она
              липла бы к верху вместе с рамкой карточки и разрезала бы её
              пополам. Разметка одна на оба экрана (`controls`), меняется
              только место. */}
          <StickyBar>
            <div className="flex w-full flex-col gap-2">{controls}</div>
          </StickyBar>

          <Card>
            <h2 className="hidden text-lg font-bold text-neutral-text md:block">
              Товары в цифрах
            </h2>
            <p className="mt-1.5 max-w-hint text-[13px] leading-relaxed text-neutral-text-secondary">
              {hint}
            </p>

            <div className="mt-4 hidden flex-col gap-4 md:flex">{controls}</div>

            <div
              className={`transition-opacity ${busy ? "opacity-60" : ""}`}
              aria-busy={busy}
            >
              <ProductRows items={items} sort={sort} />
            </div>

            {items.length ? (
              <div className="mt-5 flex flex-col items-center gap-2">
                <p className="text-[12.5px] text-neutral-text-secondary">
                  Показано {num(items.length)} из {num(total)}
                </p>
                {hasMore ? (
                  <button
                    type="button"
                    onClick={() => void loadMore()}
                    disabled={more}
                    className="h-11 w-full rounded-[10px] border-[1.5px] border-neutral-border px-5 text-sm font-bold text-neutral-text-secondary transition-colors hover:border-primary/40 hover:text-neutral-text disabled:opacity-60 md:h-10 md:w-auto"
                  >
                    {more
                      ? "Загружаем…"
                      : `Показать ещё ${num(Math.min(PRODUCTS_PAGE_SIZE, total - items.length))}`}
                  </button>
                ) : null}
              </div>
            ) : (
              // Три пустоты, и путать их нельзя: по запросу ничего не нашлось,
              // товаров без показов нет вовсе, и «в список попадают не все».
              <p className="mt-5 text-center text-[13.5px] leading-relaxed text-neutral-text-secondary">
                {searching
                  ? "По этому запросу ничего не нашлось. Поиск идёт по названию и артикулу: проверьте написание или очистите поле."
                  : sort === "unseen"
                    ? "Товаров без показов за период нет: каталог показывали целиком."
                    : "Сюда попадают товары, которые показывали достаточно часто, иначе проценты в строке ничего не значат. Пока таких нет."}
              </p>
            )}
          </Card>
        </>
      )}
    </PageColumn>
  );
}
