"use client";

import Link from "next/link";
import { Icon } from "@/components/icons";
import {
  INITIAL_SORT,
  SORTS,
  WEAK_CART,
  WEAK_CTR,
  type ProductRow,
  type Sort,
} from "@/lib/analytics";
import { DASH, num, pct, pctOrDash, plural } from "@/lib/format";
import {
  MobileObjectList,
  barShares,
  type MobileRowData,
  type Tone,
} from "./MobileObjectList";
import { useAnalyticsScope } from "./scope";

/**
 * Строки таблицы товаров — одни и те же во врезке на сводной и на странице
 * «Все товары».
 *
 * Отдельным компонентом, а не двумя кусками разметки: колонок шесть, у двух из
 * них своя подсветка порогом, и разъехавшись, два экрана говорили бы про один и
 * тот же товар разное. Пустое состояние сюда не входит намеренно — «ничего не
 * нашлось по запросу» и «таких товаров нет» это разные тексты, и знает их
 * только вызывающий.
 *
 * На телефоне вместо таблицы — список раскрывающихся строк (`MobileObjectList`):
 * шесть колонок в 390 точек не помещаются, и здесь строка отвечает на один
 * вопрос, тот, который задала сортировка. Оба списка собираются из одного
 * массива и по одним порогам, поэтому «слабая» строка на телефоне и на широком
 * экране всегда одна и та же.
 */

function rateClass(value: number | null, weak: number): string {
  if (value === null) return "text-[#9aa7b4]";
  return value < weak ? "text-[#c2410c]" : "text-neutral-text";
}

function rateTone(value: number | null, weak: number): Tone | undefined {
  if (value === null) return "muted";
  return value < weak ? "weak" : undefined;
}

const GRID =
  "grid grid-cols-[minmax(180px,1fr)_84px_84px_108px_88px_108px] items-center gap-x-3";

/**
 * Какое поле становится большим числом строки на телефоне.
 *
 * Обе «диагностические» сортировки показывают ту же долю, что и прямая: «не
 * открывают» — это тот же CTR, только снизу вверх. `unseen` показывает показы,
 * и ноль там настоящий: показов правда не было.
 */
const BIG: Record<Sort, "card_impressions" | "views" | "ctr" | "cart_rate"> = {
  views: "views",
  card_impressions: "card_impressions",
  ctr: "ctr",
  low_ctr: "ctr",
  low_cart: "cart_rate",
  unseen: "card_impressions",
};

/** Подстрочник — знаменатель большого числа, а не артикул с ценой. */
function subline(item: ProductRow, big: string, unseen: boolean): string {
  if (unseen) {
    return [item.sku ? `арт. ${item.sku}` : null, "показов не было"]
      .filter(Boolean)
      .join(" · ");
  }
  if (big === "views") {
    return `${plural(item.card_impressions, "показ", "показа", "показов")} · ${pctOrDash(item.ctr)} открывают`;
  }
  if (big === "card_impressions") {
    return `${plural(item.views, "открытие", "открытия", "открытий")} · ${pctOrDash(item.ctr)} открывают`;
  }
  if (big === "ctr") {
    return `${plural(item.card_impressions, "показ", "показа", "показов")} · ${plural(item.views, "открытие", "открытия", "открытий")}`;
  }
  return `${plural(item.views, "открытие", "открытия", "открытий")} · ${num(item.add_to_cart)} в корзину`;
}

function priceLabel(item: ProductRow): string {
  if (item.price === null) return DASH;
  return `${num(item.price)} ₽${item.unit ? `/${item.unit}` : ""}`;
}

export function ProductRows({
  items,
  sort = INITIAL_SORT,
}: {
  items: ProductRow[];
  /**
   * Чем список отсортирован. На широком экране это ничего не меняет — там
   * видны все шесть колонок сразу; на телефоне именно сортировка решает, какое
   * число станет крупным и чем его подписать.
   */
  sort?: Sort;
}) {
  const { basePath } = useAnalyticsScope();

  const big = BIG[sort];
  const unseen = sort === "unseen";
  const rate = big === "ctr" || big === "cart_rate";
  // Полосы — только у счётных метрик, и не у «не показывались»: там делить не
  // на что, весь столбец нулевой.
  const bars = barShares(
    items.map((item) => (big === "views" ? item.views : item.card_impressions)),
    !rate && !unseen,
  );

  const mobileRows: MobileRowData[] = items.map((item, index) => {
    const name = item.name ?? `Товар #${item.product_id}`;
    return {
      key: item.product_id,
      thumb: item.image_url ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={item.image_url} alt="" loading="lazy" className="size-full object-cover" />
      ) : (
        <Icon name="image" className="text-[22px]" />
      ),
      name,
      sub: subline(item, big, unseen),
      big:
        big === "ctr"
          ? pctOrDash(item.ctr)
          : big === "cart_rate"
            ? pctOrDash(item.cart_rate)
            : num(big === "views" ? item.views : item.card_impressions),
      bigTone:
        big === "ctr"
          ? rateTone(item.ctr, WEAK_CTR)
          : big === "cart_rate"
            ? rateTone(item.cart_rate, WEAK_CART)
            : undefined,
      bar: bars[index],
      cells: [
        { label: "Показы", value: num(item.card_impressions) },
        { label: "Открытия", value: num(item.views) },
        {
          label: "Открывают",
          value: pctOrDash(item.ctr),
          tone: rateTone(item.ctr, WEAK_CTR),
        },
        { label: "В корзину", value: num(item.add_to_cart) },
        {
          label: "Кладут",
          value: pctOrDash(item.cart_rate),
          tone: rateTone(item.cart_rate, WEAK_CART),
        },
        { label: "Цена", value: priceLabel(item) },
      ],
      href: `${basePath}/products/${item.product_id}`,
    };
  });

  return (
    <>
      {/* Телефон: одно число крупно, остальные пять — по нажатию. Список
          выходит на края карточки, потому что разделители строк, не доходящие
          до края, читаются как рамка внутри рамки. */}
      <div className="-mx-5 sm:-mx-6 md:hidden">
        <MobileObjectList
          // Раскрытая строка закрывается при смене сортировки: список
          // пересобирается в другом порядке, и оставленная открытой строка
          // оказывалась бы раскрыта где-то в его середине без причины.
          key={sort}
          columnLabel="Товар"
          valueLabel={
            SORTS.find((option) => option.value === sort)?.col ?? "Открытий"
          }
          rows={mobileRows}
          openLabel="Открыть карточку"
        />
      </div>

      <div className="mt-5 hidden overflow-x-auto md:block">
        <div className="min-w-[700px]">
          <div
            className={`${GRID} border-b border-[#f0f2f4] px-2 pb-2.5 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary`}
          >
            <span>Товар</span>
            <span className="text-right">Показы</span>
            <span className="text-right">Открытия</span>
            <span className="text-right">Открывают</span>
            <span className="text-right">В корзину</span>
            <span className="text-right">Кладут</span>
          </div>

          <div className="flex flex-col">
            {items.map((item) => (
              <Link
                key={item.product_id}
                href={`${basePath}/products/${item.product_id}`}
                className={`${GRID} rounded-lg border-b border-[#f6f7f8] px-2 py-3 transition-colors hover:bg-[#f9fafb]`}
              >
                <div className="flex min-w-0 items-center gap-3">
                  <div className="flex size-11 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[#f0f2f4]">
                    {item.image_url ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={item.image_url}
                        alt=""
                        loading="lazy"
                        className="size-full object-cover"
                      />
                    ) : (
                      <Icon name="image" className="text-[22px] text-[#9aa7b4]" />
                    )}
                  </div>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-bold text-neutral-text">
                      {item.name ?? `Товар #${item.product_id}`}
                    </p>
                    <p className="mt-0.5 truncate text-xs text-neutral-text-secondary">
                      {[
                        item.sku,
                        item.price !== null ? priceLabel(item) : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  </div>
                </div>
                <span className="text-right text-sm text-neutral-text">
                  {num(item.card_impressions)}
                </span>
                <span className="text-right text-sm text-neutral-text">
                  {num(item.views)}
                </span>
                <span
                  className={`text-right text-sm font-bold ${rateClass(item.ctr, WEAK_CTR)}`}
                >
                  {pct(item.ctr) ?? DASH}
                </span>
                <span className="text-right text-sm text-neutral-text">
                  {num(item.add_to_cart)}
                </span>
                <span
                  className={`text-right text-sm font-bold ${rateClass(item.cart_rate, WEAK_CART)}`}
                >
                  {pct(item.cart_rate) ?? DASH}
                </span>
              </Link>
            ))}
          </div>
        </div>
      </div>
    </>
  );
}
