"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { Card, ColumnLabel } from "@/components/analytics/Card";
import { DetailHeader } from "@/components/analytics/DetailHeader";
import { DetailHero, type DetailMetric } from "@/components/analytics/DetailHero";
import { HintItem, InfoHint } from "@/components/analytics/InfoHint";
import { Unavailable, useFailureLog } from "@/components/analytics/States";
import { StatGrid, type Stat } from "@/components/analytics/Stats";
import { Icon } from "@/components/icons";
import { DASH, num, pct, plural, watchTime } from "@/lib/format";
import {
  DEFAULT_DAYS,
  NotFoundError,
  PROJECT_TYPE_LABELS,
  WEAK_CTR,
  fetchProject,
  fetchProjectTimeline,
  type ProjectAnalyticsResponse,
  type ProjectProductRow,
  type ProjectTimelinePoint,
} from "@/lib/expert-analytics";

import { DataSourceNote, NotFound, SectionSkeleton, SourcesPanel } from "../../ui";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Одна работа: итоги, график по дням, откуда её открывали, место среди своих и
 * товары интерьера.
 *
 * Четыре метрики стоят чипами под графиком, а не отдельной плиткой чисел: чип
 * несёт свою метрику вместе со своим числом и дельтой, и ни одно число не
 * исчезает с экрана до клика.
 *
 * «Не найдено» и «сервис лёг» — разные экраны. Первое означает «такой работы у
 * вас нет» и предлагать «повторить» там нечего; второе — что отчёты лежат, и
 * заглушка перепроверяет связь сама.
 */

type Metric = "card_impressions" | "views" | "favorites_added" | "shares";

const METRICS: Record<Metric, { label: string; title: string; hero: string }> = {
  card_impressions: {
    label: "Показы",
    title: "Показы карточки",
    hero: "Карточку работы показывали в ленте и поиске",
  },
  views: {
    label: "Открытия",
    title: "Открытия работы",
    hero: "Работу открывали",
  },
  favorites_added: {
    label: "В избранное",
    title: "Сохранения в избранное",
    hero: "Работу сохраняли в избранное",
  },
  shares: {
    label: "Поделились",
    title: "Нажатия «поделиться»",
    hero: "Работой делились",
  },
};

export function ProjectClient({ projectId }: { projectId: number }) {
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [data, setData] = useState<ProjectAnalyticsResponse | null>(null);
  const [points, setPoints] = useState<ProjectTimelinePoint[]>([]);
  const [failed, setFailed] = useState(false);
  const [missing, setMissing] = useState(false);
  const [busy, setBusy] = useState(false);
  const log = useFailureLog();

  const requestId = useRef(0);

  const load = useCallback(
    async (nextDays: number) => {
      const id = ++requestId.current;
      setBusy(true);
      try {
        const [project, timeline] = await Promise.all([
          fetchProject(projectId, nextDays),
          fetchProjectTimeline(projectId, nextDays),
        ]);
        if (id !== requestId.current) return;
        setData(project);
        setPoints(timeline.points ?? []);
        setFailed(false);
        setMissing(false);
        log.recovered();
      } catch (error) {
        if (id !== requestId.current) return;
        // 404 — это ответ, а не сбой: работы с таким id у вас нет. Повторять
        // такой запрос по таймеру значило бы стучаться в дверь, за которой
        // заведомо никого.
        if (error instanceof NotFoundError) {
          setMissing(true);
          return;
        }
        log.failed(error);
        setFailed(true);
      } finally {
        if (id === requestId.current) setBusy(false);
      }
    },
    [projectId, log],
  );

  useEffect(() => {
    void load(days);
  }, [days, load]);

  const retry = useCallback(() => load(days), [load, days]);

  if (missing) {
    return (
      <PageColumn>
        <NotFound text="Такой работы в вашем портфолио нет. Возможно, её удалили или ссылка ведёт на чужой проект." />
      </PageColumn>
    );
  }

  const project = data?.project;
  const totals = data?.totals;

  const metrics: DetailMetric<Metric>[] = (Object.keys(METRICS) as Metric[]).map(
    (value) => ({
      value,
      label: METRICS[value].label,
      title: METRICS[value].title,
      hero: METRICS[value].hero,
      total: totals?.[value],
      previous: data?.previous?.[value],
      note:
        value === "favorites_added" && totals?.favorites_removed
          ? `Из избранного за это же время убрали ${num(totals.favorites_removed)}.`
          : value === "shares"
            ? "Куда ушла ссылка, мы не знаем: в событии лежит выбранный пункт меню, а не адресат."
            : undefined,
    }),
  );

  return (
    <PageColumn>
      <DetailHeader
        backHref="/expert/analytics#projects"
        backLabel="Все работы"
        title={project?.name ?? `Работа #${projectId}`}
        subtitle={
          project
            ? [
                project.type ? PROJECT_TYPE_LABELS[project.type] : null,
                project.product_count > 0
                  ? plural(project.product_count, "товар", "товара", "товаров")
                  : null,
              ]
                .filter(Boolean)
                .join(" · ") || null
            : null
        }
        badge={project && !project.is_published ? "Черновик" : null}
        days={days}
        onDays={setDays}
      />

      {failed ? (
        <Unavailable onRetry={retry} />
      ) : !data ? (
        <SectionSkeleton rows={2} />
      ) : (
        <div
          className={`flex flex-col gap-6 transition-opacity ${busy ? "opacity-60" : ""}`}
          aria-busy={busy}
        >
          {project && !project.is_published ? (
            <div className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3.5">
              <Icon name="visibility_off" className="shrink-0 text-xl text-amber-500" />
              <p className="text-sm leading-snug text-amber-800">
                <span className="font-semibold">Работа не опубликована</span> — в
                ленте и поиске её не показывают, поэтому новых показов у неё не
                будет. Числа ниже — то, что она успела набрать.
              </p>
            </div>
          ) : null}

          <DetailHero
            days={days}
            points={points}
            metrics={metrics}
            hint="Показ: карточка попалась на глаза в ленте или поиске. Открытие: зашли внутрь работы."
          />

          <QualityCard data={data} />

          <div className="grid items-start gap-6 lg:grid-cols-2">
            <SourcesPanel
              bySource={data.by_source}
              title="Откуда открывали работу"
              hint="Через какие экраны приложения заходили внутрь этой работы."
            />
            <PositionCard data={data} />
          </div>

          <ProductsCard products={data.products} />

          <DataSourceNote note={data.data_source_note} />
        </div>
      )}
    </PageColumn>
  );
}

/**
 * Качество карточки: как часто её открывают и сколько держат на экране.
 *
 * Серединное значение рядом с каждым числом обязательно: «0,4 с» ничего не
 * значит, пока не известно, что обычная карточка держится 1,2 с.
 *
 * **Плитки «Место среди ваших» здесь нет намеренно.** Место работы среди своих
 * же видно и без неё: список работ сортируется теми же числами, и строка сама
 * показывает, где работа стоит. Плитка повторяла список другим способом, а
 * стоила целой четверти карточки. Что от `portfolio_rank` действительно нужно,
 * осталось: серединные значения, без которых соседние числа не читаются.
 */
function QualityCard({ data }: { data: ProjectAnalyticsResponse }) {
  const { totals, portfolio_rank: rank } = data;
  // Ноль миллисекунд — это «не измеряли», а не «карточка была на экране
  // нисколько»: показ длиной в ноль невозможен, поле просто не прислал
  // продюсер (старые сборки шлют показ без `visible_ms`). Сервер по этой же
  // причине выкидывает такие работы из медианы в `_portfolio_rank`, и делить
  // ноль на показы здесь значило бы рисовать «0,0 с» там, где сервер честно
  // молчит.
  const perImpression =
    totals.card_impressions && totals.card_visible_ms
      ? Math.round(totals.card_visible_ms / totals.card_impressions)
      : null;

  const cells: Stat[] = [
    {
      key: "ctr",
      label: "Открывают",
      value: pct(totals.ctr) ?? DASH,
      hint:
        totals.ctr === null
          ? "показов пока мало, чтобы считать"
          : totals.ctr < WEAK_CTR
            ? "ниже обычного: снаружи карточка не цепляет"
            : "сколько показов заканчивается открытием",
      tone: totals.ctr === null ? "muted" : totals.ctr < WEAK_CTR ? "accent" : undefined,
    },
    {
      key: "median",
      label: "Обычно у ваших работ",
      value: pct(rank.median_ctr) ?? DASH,
      hint: "столько показов заканчивается открытием у остальных",
      tone: rank.median_ctr === null ? "muted" : undefined,
    },
    {
      key: "visible",
      label: "Карточку смотрят",
      value: perImpression === null ? DASH : `${(perImpression / 1000).toFixed(1)} с`,
      // Прочерк прочерку рознь, и подпись обязана говорить, какой именно:
      // «не показывали» и «показывали, но время не присылали» — разные факты, и
      // второй из них про версию приложения, а не про эту работу.
      hint:
        perImpression === null
          ? totals.card_impressions === 0
            ? "за период карточку не показывали"
            : "приложение не присылало время показа: так шлют старые сборки"
          : rank.median_visible_ms_per_impression === null
            ? "в среднем на один показ"
            : `обычно у ваших ${(rank.median_visible_ms_per_impression / 1000).toFixed(1)} с`,
      tone: perImpression === null ? "muted" : undefined,
    },
  ];

  return (
    <Card
      title="Как работает карточка"
      hint="Что видно снаружи, до открытия работы: обложка и название. От этого и зависит, откроют работу или пролистают."
      titleHint={
        <InfoHint label="Как читать эти числа">
          <HintItem term="Обычно у ваших работ">
            серединное значение, а не среднее по портфолио. Одна работа с
            десятью тысячами показов задала бы среднее в одиночку. Работы, у
            которых показов слишком мало, в счёт не идут.
          </HintItem>
          <HintItem term="Карточку смотрят">
            сколько времени карточка держалась на экране в среднем за один
            показ. Мало времени при многих показах значит, что мимо неё
            пролистывают.
          </HintItem>
        </InfoHint>
      }
    >
      <div className="mt-5">
        <StatGrid cells={cells} />
      </div>
      {totals.card_visible_ms ? (
        <p className="mt-4 text-[12.5px] leading-relaxed text-neutral-text-secondary">
          Суммарно карточка была на экране {watchTime(totals.card_visible_ms)}.
        </p>
      ) : null}
    </Card>
  );
}

/**
 * Средняя позиция в выдаче — тремя числами, а не одним средним.
 *
 * Позицию несут не все события: старые сборки её не шлют, у показа из «похожих»
 * её нет по смыслу. Поэтому знаменатель обязан стоять рядом: «позиция 5» и
 * «позиция 5, посчитанная по двум событиям из тысячи» — разные утверждения.
 */
function PositionCard({ data }: { data: ProjectAnalyticsResponse }) {
  const { position } = data;
  const share =
    position.events_total > 0
      ? position.events_with_position / position.events_total
      : null;

  return (
    <Card
      title="Где вас показывают"
      hint="Средняя позиция карточки в списке на момент показа. Первая строка выше десятой, и открывают её чаще, чем зависело бы от обложки."
    >
      <div className="mt-5">
        <ColumnLabel>Средняя позиция</ColumnLabel>
        <p className="text-3xl font-bold text-neutral-text">
          {position.average === null ? DASH : position.average.toFixed(1)}
        </p>
        <p className="mt-2 text-[12.5px] leading-relaxed text-neutral-text-secondary">
          {position.average === null
            ? "Позицию не присылали ни разу за период. Это не «первое место»: считать среднюю не из чего. Старые сборки приложения позицию не передают."
            : `Посчитано по ${num(position.events_with_position)} показам из ${num(
                position.events_total,
              )}${share !== null ? ` (${pct(share)})` : ""}. У остальных позиции нет: показ из блока «похожие» её не несёт, и старые сборки приложения её не присылают.`}
        </p>
      </div>
    </Card>
  );
}

/**
 * Товары интерьера — список без чисел, и это не пробел.
 *
 * Переход «из работы в товар» приезжает как `view` товара с `source='project'`,
 * то есть без id конкретной работы: приписать его этой странице нечем. Вдобавок
 * товар чужой — он принадлежит поставщику, и его числа специалисту показывать
 * не наше дело. Список остаётся, потому что отвечает на другой вопрос: из чего
 * собран интерьер.
 */
function ProductsCard({ products }: { products: ProjectProductRow[] }) {
  if (!products.length) return null;

  return (
    <Card
      title="Товары в интерьере"
      hint="Из чего собрана работа. Чисел по этим товарам здесь нет. Переход в карточку товара приложение присылает без названия работы, приписать его этой странице нечем."
    >
      <div className="mt-5 grid gap-3 sm:grid-cols-2">
        {products.map((product) => (
          <div
            key={product.product_id}
            className="flex items-center gap-3 rounded-lg border border-[#f0f2f4] p-3"
          >
            <div className="flex size-12 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[#f0f2f4]">
              {product.thumbnail_url ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={product.thumbnail_url} alt="" className="size-full object-cover" />
              ) : (
                <Icon name="image" className="text-[22px] text-[#9aa7b4]" />
              )}
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-bold text-neutral-text">
                {product.name ?? `Товар #${product.product_id}`}
              </p>
              <p className="mt-0.5 truncate text-xs text-neutral-text-secondary">
                {[
                  product.company_name,
                  product.price !== null
                    ? `${num(product.price)} ₽${product.unit ? `/${product.unit}` : ""}`
                    : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}
