"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  DEFAULT_DAYS,
  fetchProduct,
  fetchProductTimeline,
  sourceRows,
  WEAK_CTR,
  type InitialProduct,
  type ProductAnalyticsResponse,
  type ProductTimelinePoint,
} from "@/lib/analytics";
import { DASH, num, pct } from "@/lib/format";
import { Icon } from "@/components/icons";
import { BarList } from "@/components/analytics/BarList";
import { Card } from "@/components/analytics/Card";
import { DetailHeader } from "@/components/analytics/DetailHeader";
import { DetailHero } from "@/components/analytics/DetailHero";
import {
  Skeleton,
  Unavailable,
  useFailureLog,
} from "@/components/analytics/States";
import { PositionPanel } from "@/components/analytics/Stats";
import { useAnalyticsScope } from "@/components/analytics/scope";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Аналитика одного товара.
 *
 * Отвечает на вопрос, которого нет в таблице сводной: не «сколько», а «почему
 * столько». Отсюда состав экрана — место товара среди своих же за тот же
 * период, время карточки на экране (объясняет низкий CTR лучше самого CTR),
 * место в выдаче и источники показов.
 */

/**
 * Метрики графика. `hero` — строка над большим числом: она объясняет, что
 * именно случилось, потому что «Показы» само по себе не отличает «карточку
 * увидели в ленте» от «зашли внутрь».
 */
const CHART_METRICS = [
  {
    value: "card_impressions" as const,
    label: "Показы",
    title: "Показы",
    hero: "Карточка попадалась на глаза",
  },
  {
    value: "views" as const,
    label: "Открытия",
    title: "Открытия карточки",
    hero: "Карточку открывали",
  },
  {
    value: "add_to_cart" as const,
    label: "В корзину",
    title: "Добавления в корзину",
    hero: "Товар клали в корзину",
  },
  {
    value: "favorites_added" as const,
    label: "В избранное",
    title: "Добавления в избранное",
    hero: "Товар добавляли в избранное",
  },
];

/** Миллисекунды на показ → «1,2 с». Десятые: разница между 0,4 и 0,9 здесь и есть смысл блока. */
function seconds(ms: number | null): string {
  return ms === null
    ? DASH
    : `${(ms / 1000).toLocaleString("ru-RU", { maximumFractionDigits: 1 })} с`;
}

/**
 * Вывод по паре «время на экране + доля открытий».
 *
 * null означает «сказать нечего»: либо доля не посчитана, либо времени слишком
 * мало для суждения. Фраза наугад здесь хуже молчания — её прочтут как факт,
 * а это гипотеза.
 */
function verdict(
  secondsPerImpression: number | null,
  ctr: number | null,
): string | null {
  if (secondsPerImpression === null || ctr === null) return null;
  if (secondsPerImpression < 0.8 && ctr < WEAK_CTR)
    return "Карточку пролистывают, не рассматривая. Обычно дело в главном фото: на нём не видно, что это за товар.";
  if (secondsPerImpression >= 1.5 && ctr < WEAK_CTR)
    return "Карточку рассматривают, но не открывают. Значит, вопрос не к фото, а к цене или названию.";
  return null;
}

export function ProductClient({
  companyId,
  productId,
  initial,
}: {
  companyId: number;
  productId: number;
  initial: InitialProduct;
}) {
  const { basePath } = useAnalyticsScope();
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [data, setData] = useState<ProductAnalyticsResponse | null>(
    initial.product,
  );
  const [points, setPoints] = useState<ProductTimelinePoint[]>(
    initial.timeline?.points ?? [],
  );
  const [failed, setFailed] = useState(initial.failed);
  const log = useFailureLog();
  const [busy, setBusy] = useState(false);

  // Первый прогон пропускаем: ровно эти числа уже приехали с сервера.
  const skip = useRef(true);

  const load = useCallback(
    async (nextDays: number) => {
      setBusy(true);
      try {
        const [next, timeline] = await Promise.all([
          fetchProduct(companyId, productId, nextDays),
          fetchProductTimeline(companyId, productId, nextDays),
        ]);
        setData(next);
        setPoints(timeline.points ?? []);
        setFailed(false);
        log.recovered();
      } catch (error) {
        log.failed(error);
        setFailed(true);
      } finally {
        setBusy(false);
      }
    },
    [companyId, productId, log],
  );

  useEffect(() => {
    if (skip.current) {
      skip.current = false;
      return;
    }
    void load(days);
  }, [days, load]);

  const product = data?.product;
  const totals = data?.totals;

  // Среднее время карточки на экране — на ОДИН показ. Суммарные минуты сами по
  // себе ничего не говорят: у товара с тысячей показов они большие всегда.
  //
  // Ноль миллисекунд при непустых показах — это «не измеряли», а не «карточка
  // была на экране нисколько»: показ длиной в ноль невозможен, поле просто не
  // прислал продюсер. Отсюда `null` и отдельное состояние ниже — тот же разбор,
  // что у позиции в выдаче.
  const visiblePerImpression =
    totals && totals.card_impressions > 0 && totals.card_visible_ms > 0
      ? totals.card_visible_ms / totals.card_impressions
      : null;

  const dwellVerdict = verdict(
    visiblePerImpression === null ? null : visiblePerImpression / 1000,
    totals?.ctr ?? null,
  );

  return (
    <PageColumn>
      <DetailHeader
        backHref={`${basePath}#products`}
        backLabel="Вся аналитика"
        title={product?.name ?? `Товар #${productId}`}
        subtitle={
          product
            ? [
                product.sku,
                product.price !== null
                  ? `${num(product.price)} ₽${product.unit ? `/${product.unit}` : ""}`
                  : null,
              ]
                .filter(Boolean)
                .join(" · ") || null
            : null
        }
        badge={product && !product.is_published ? "не опубликован" : null}
        days={days}
        onDays={setDays}
      />

      {failed ? (
        <Unavailable onRetry={() => load(days)} />
      ) : !data || !totals ? (
        <Skeleton />
      ) : (
        <div
          className={`flex flex-col gap-6 transition-opacity ${
            busy ? "opacity-60" : ""
          }`}
          aria-busy={busy}
        >
          <DetailHero
            days={days}
            points={points}
            hint="Показ значит, что карточку увидели в ленте или поиске. Открытие значит, что зашли внутрь. Это разные шаги. Дни считаются по московскому времени."
            metrics={CHART_METRICS.map((metric) => ({
              ...metric,
              total: totals[metric.value],
              // previous равен null, когда сравнение не запрашивали; нули внутри
              // объекта — это уже честное «в прошлом периоде событий не было».
              previous: data.previous?.[metric.value],
              // Снятия из избранного своего чипа не заслуживают — это не шаг
              // покупателя вперёд, — но и потеряться при переезде плитки не
              // должны: без них «добавили 12» читается как «держат 12».
              note:
                metric.value === "favorites_added"
                  ? `Из избранного за это же время убрали ${num(totals.favorites_removed)}.`
                  : undefined,
            }))}
          />

          <div className="grid items-start gap-6 lg:grid-cols-2">
            <Card
              title="Сколько держали на экране"
              hint="Сколько времени карточка была видна за один показ. Полсекунды значит, что мимо неё пролистали, а не отказались от товара."
            >
              {/* Число или прочерк стоит всегда: пустое место читается как
                  поломка, а прочерк это ответ. Объяснение под ним говорит,
                  почему прочерк, потому что «не показывали» и «не измеряли»
                  разные вещи. */}
              <div className="mt-4 flex items-baseline gap-3">
                <span
                  className={`text-[32px] font-bold leading-none ${
                    visiblePerImpression === null
                      ? "text-[#9aa7b4]"
                      : "text-neutral-text"
                  }`}
                >
                  {seconds(visiblePerImpression)}
                </span>
                <span className="text-[13px] font-bold text-neutral-text-secondary">
                  в среднем на показ
                </span>
              </div>

              {visiblePerImpression === null ? (
                <p className="mt-2 text-[12.5px] leading-relaxed text-neutral-text-secondary">
                  {totals.card_impressions === 0
                    ? "За период карточку не показывали, поэтому и мерить было нечего."
                    : "Показы были, но время на экране приложение пока не присылает. Появится по мере обновления приложения у покупателей. Прочерк здесь не ноль секунд."}
                </p>
              ) : (
                <>
                  {/* Медиана, а не сумма минут: у товара с тысячей показов
                      сумма большая всегда и ни о чём не говорит, а «у типичного
                      1,2 с» сразу показывает, много это или мало. Товары,
                      которые время не присылали, в неё не входят. */}
                  <p className="mt-2 text-[12.5px] leading-relaxed text-neutral-text-secondary">
                    {data.catalog_rank.median_visible_ms_per_impression !== null
                      ? `У обычного вашего товара ${seconds(
                          data.catalog_rank.median_visible_ms_per_impression,
                        )} на показ.`
                      : "Сравнить не с чем: у остальных товаров время на экране пока не измерено."}
                  </p>
                  {/* Гипотеза, а не диагноз, поэтому обычным текстом блока, без
                      цветной плашки. Молчит, когда сказать нечего. */}
                  {dwellVerdict ? (
                    <p className="mt-3 text-[13px] leading-relaxed text-neutral-text">
                      {dwellVerdict}
                    </p>
                  ) : null}
                </>
              )}
            </Card>

            <PositionPanel position={data.position} />
          </div>

          {/* Во всю ширину: у полос источников длинные подписи, и в половине
              колонки они переносятся посреди названия экрана. */}
          <Card
            title="Откуда приходят"
            hint="Места приложения, из которых открывали именно эту карточку."
          >
            <div className="mt-4">
              <BarList
                rows={sourceRows(data.by_source, "view")}
                empty="За этот период карточку не открывали."
              />
            </div>
          </Card>

          <Card
            title="Делятся ли товаром"
            hint="Только нажатия на кнопку. Куда ушла ссылка, мы знать не можем: в событии лежит выбранный пункт системного меню, а не адресат и не факт доставки."
          >
            <div className="mt-4 grid gap-4 sm:grid-cols-3">
              <div className="rounded-lg bg-[#f9fafb] p-4">
                <p className="text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
                  Нажали «поделиться»
                </p>
                <p className="mt-1.5 text-2xl font-bold text-neutral-text">
                  {num(totals.shares)}
                </p>
              </div>
              <div className="rounded-lg bg-[#f9fafb] p-4">
                <p className="text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
                  Пришли по ссылке
                </p>
                <p className="mt-1.5 text-2xl font-bold text-neutral-text">
                  {num(data.by_source.view?.share ?? 0)}
                </p>
                <p className="mt-1 text-xs leading-snug text-neutral-text-secondary">
                  открытия с источником «по ссылке»
                </p>
              </div>
              {/*
                Третье число отвечает на вопрос, ради которого блок и читают:
                был ли от репоста толк. Оно из того же разреза «по ссылке», что
                и предыдущее, — те же люди, тот же период, поэтому их можно
                держать рядом. Отношения между «нажали» и «пришли» здесь нет и
                не будет: см. оговорку под плитками.
              */}
              <div className="rounded-lg bg-[#f9fafb] p-4">
                <p className="text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
                  Из них положили в корзину
                </p>
                <p className="mt-1.5 text-2xl font-bold text-neutral-text">
                  {num(data.by_source.add_to_cart?.share ?? 0)}
                </p>
                <p className="mt-1 text-xs leading-snug text-neutral-text-secondary">
                  добавления в корзину из того же источника
                </p>
              </div>
            </div>
            <p className="mt-4 text-[12.5px] leading-relaxed text-neutral-text-secondary">
              Связать конкретный репост с конкретным возвратом нечем: это два
              разных события, и общего ключа у них нет.
            </p>
          </Card>

          <div className="flex items-start gap-2.5 rounded-xl border border-neutral-border bg-white px-4 py-3.5">
            <Icon name="mobile" className="shrink-0 text-[20px] text-neutral-text-secondary" />
            <p className="text-[12.5px] leading-relaxed text-neutral-text-secondary">
              {data.data_source_note}. Счётчик просмотров на самой карточке
              считает ещё и сайт, поэтому он всегда будет больше.
              {" "}
              {pct(totals.ctr) ? "" : "Проценты появятся, когда показов станет больше."}
            </p>
          </div>
        </div>
      )}
    </PageColumn>
  );
}
