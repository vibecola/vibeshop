"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  DEFAULT_DAYS,
  INITIAL_SCOPE,
  INITIAL_SORT,
  INITIAL_VIDEO_SORT,
  METRICS,
  VIDEO_PREVIEW_LIMIT,
  fetchBreakdown,
  fetchOverview,
  fetchProducts,
  fetchTimeline,
  fetchVideos,
  type BreakdownResponse,
  type InitialAnalytics,
  type Metric,
  type OverviewResponse,
  type ProductRow,
  type Sort,
  type TimelinePoint,
  type VideoRow,
  type VideoSort,
} from "@/lib/analytics";
import { periodLabel } from "@/lib/format";
import { Icon } from "@/components/icons";
import { AudiencePanel, ContactsPanel } from "@/components/analytics/BreakdownPanels";
import { DetailHero, type DetailMetric } from "@/components/analytics/DetailHero";
import { Funnel } from "@/components/analytics/Funnel";
import { ProfilePanel, SourcesPanel } from "@/components/analytics/ProfilePanel";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { StickyBar } from "@/components/analytics/StickyBar";
import {
  NoData,
  Skeleton,
  Unavailable,
  useFailureLog,
} from "@/components/analytics/States";

import { ObjectsCard } from "./ObjectsCard";
import { PageColumn } from "@/components/cabinet/PageColumn";

const PERIODS = [
  { value: 7, label: "7 дней" },
  { value: 30, label: "30 дней" },
  { value: 90, label: "90 дней" },
] as const;

type Props = {
  companyId: number | null;
  initial: InitialAnalytics;
};

/**
 * Экран аналитики.
 *
 * Первый кадр приезжает готовым: страница-серверный компонент уже сходила в
 * api-server и передала сюда сводку (вместе с прошлым периодом), график, топ,
 * врезку роликов и разрезы. Здесь догружается только то, что человек переключил
 * сам — период и сортировка. Метрика графика запроса не стоит вовсе: все три её
 * значения приходят в одной точке таймлайна, а сравнение с прошлым периодом
 * лежит внутри самой сводки — поэтому чипы под графиком показывают все три
 * числа сразу, не дожидаясь нажатия.
 */
export function AnalyticsClient({ companyId, initial }: Props) {
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [sort, setSort] = useState<Sort>(INITIAL_SORT);
  // Сортировка соседней вкладки той же карточки. Своя: списки разные, и
  // «больше всего просмотров» у ролика не то же поле, что у товара.
  const [videoSort, setVideoSort] = useState<VideoSort>(INITIAL_VIDEO_SORT);

  const [overview, setOverview] = useState<OverviewResponse | null>(
    initial.overview,
  );
  const [points, setPoints] = useState<TimelinePoint[]>(
    initial.timeline?.points ?? [],
  );
  const [items, setItems] = useState<ProductRow[]>(initial.products?.items ?? []);
  const [videos, setVideos] = useState<VideoRow[]>(initial.videos?.items ?? []);
  const [contacts, setContacts] = useState<BreakdownResponse | null>(
    initial.contacts,
  );
  const [contactMethods, setContactMethods] = useState<BreakdownResponse | null>(
    initial.contactMethods,
  );
  const [contactActions, setContactActions] = useState<BreakdownResponse | null>(
    initial.contactActions,
  );
  const [failed, setFailed] = useState(initial.failed);
  const log = useFailureLog();
  const [busy, setBusy] = useState(false);

  // Первый прогон эффектов пропускается: ровно эти данные уже пришли с
  // сервера, и повторный запрос за ними — лишний поход через nginx сразу после
  // загрузки страницы.
  const skipPeriod = useRef(true);
  const skipSort = useRef(true);

  // Каждому запросу свой номер: ответ применяется, только если он последний.
  // Без этого быстрый щелчок «7 дней → 90 дней → 7 дней» мог бы закончиться
  // числами за 90 при выбранных семи, и на экране это выглядело бы как ошибка
  // в подсчётах, а не как гонка. Та же защита стоит у специалиста.
  const requestId = useRef(0);

  // Текущая сортировка роликов — в ref, а не в зависимостях `loadPeriod`.
  // Зависимостью она тянула бы за собой перезагрузку всего экрана на каждое
  // переключение таблетки; а зашитым `INITIAL_VIDEO_SORT`, как было раньше,
  // `loadPeriod` спорил бы с эффектом ниже: при смене периода оба запроса
  // летели бы разом, и на экран попадал бы тот, кто ответил последним.
  const videoSortRef = useRef(videoSort);

  const loadPeriod = useCallback(
    async (nextDays: number) => {
      if (!companyId) return;
      const id = ++requestId.current;
      // Чем этот поход считает врезку роликов. Если человек успел переключить
      // сортировку, пока грузился период, за неё сходил уже свой эффект, и
      // класть на экран приехавшее сюда старое значение нельзя.
      const videoOrder = videoSortRef.current;
      setBusy(true);
      try {
        const [data, timeline, videoList, contactList, methods, actions] =
          await Promise.all([
            // Прошлый период считается на сервере тем же запросом
            // (?compare=previous) — два похода за сдвинутыми окнами
            // разъезжались бы на границе суток.
            fetchOverview(companyId, nextDays),
            fetchTimeline(companyId, nextDays, INITIAL_SCOPE),
            // Врезки — украшение сводки: их неудача не должна уронить экран с
            // числами, поэтому она гасится здесь, а не поднимает `failed`.
            fetchVideos(
              companyId,
              nextDays,
              videoOrder,
              VIDEO_PREVIEW_LIMIT,
            ).catch(() => null),
            // Контакты и каналы — оба: первый точнее, но приходит только со
            // сборок, которые шлют `contact_id`; второй остаётся запасным,
            // иначе у остальных карточка была бы пустой.
            fetchBreakdown(companyId, nextDays, "contact", "profile").catch(
              () => null,
            ),
            fetchBreakdown(
              companyId,
              nextDays,
              "contact_method",
              "profile",
            ).catch(() => null),
            fetchBreakdown(
              companyId,
              nextDays,
              "contact_action",
              "profile",
            ).catch(() => null),
          ]);
        if (id !== requestId.current) return;

        setOverview(data);
        setPoints(timeline.points ?? []);
        if (videoSortRef.current === videoOrder) {
          setVideos(videoList?.items ?? []);
        }
        setContacts(contactList);
        setContactMethods(methods);
        setContactActions(actions);
        setFailed(false);
        log.recovered();
      } catch (error) {
        if (id !== requestId.current) return;
        log.failed(error);
        setFailed(true);
      } finally {
        if (id === requestId.current) setBusy(false);
      }
    },
    [companyId, log],
  );

  useEffect(() => {
    if (skipPeriod.current) {
      skipPeriod.current = false;
      return;
    }
    void loadPeriod(days);
  }, [days, loadPeriod]);

  useEffect(() => {
    if (skipSort.current) {
      skipSort.current = false;
      return;
    }
    if (!companyId) return;
    // Отменяем применение ответа, а не сам запрос: при быстром переборе
    // сортировок ранний ответ легко приходит позже и без этой проверки
    // перезаписал бы таблицу, подпись над которой говорит уже про другую.
    let cancelled = false;
    fetchProducts(companyId, days, sort)
      .then((data) => !cancelled && setItems(data.items ?? []))
      .catch((error) => {
        if (cancelled) return;
        log.failed(error);
        setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [companyId, days, sort, log]);

  // Сортировка роликов — своим эффектом, и он сначала сверяется с ref: смену
  // периода отрабатывает `loadPeriod`, а второй запрос за тем же был бы гонкой
  // с ним. Сравнение с ref заодно заменяет «пропустить первый прогон»: на
  // первом прогоне значения совпадают по построению.
  //
  // Неудача здесь не поднимает `failed`: ролики — соседняя вкладка врезки, и
  // терять из-за них экран с числами товаров нельзя. Список остаётся прежним:
  // показать старый порядок честнее, чем пустую таблицу.
  useEffect(() => {
    if (videoSortRef.current === videoSort) return;
    videoSortRef.current = videoSort;
    if (!companyId) return;

    let cancelled = false;
    fetchVideos(companyId, days, videoSort, VIDEO_PREVIEW_LIMIT)
      .then((data) => !cancelled && setVideos(data.items ?? []))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [companyId, days, videoSort]);

  // Заглушка «сервис недоступен» зовёт это сама по таймеру, поэтому промис
  // возвращается наружу: следующая проверка ставится после ответа на текущую,
  // а не поверх неё.
  const retry = useCallback(() => loadPeriod(days), [loadPeriod, days]);

  // «Данных нет» — это не «сервис лёг»: период просто пустой, и на экране
  // должно стоять предложение взять шире, а не кнопка «повторить».
  const blank =
    overview !== null &&
    overview.products.card_impressions === 0 &&
    overview.products.views === 0 &&
    overview.profile.card_impressions === 0 &&
    overview.profile.views === 0 &&
    overview.orders.count === 0;

  // Чипы под графиком, а не переключатель в углу карточки: чип несёт свою
  // метрику вместе со своим числом и дельтой, поэтому на экране видны все три
  // сразу, а не только выбранная. Тот же блок стоит на страницах товара и
  // ролика, у специалиста и в админской копии — сводная компании была
  // последним местом со старым `Hero`.
  const productMetrics: DetailMetric<Metric>[] = (
    Object.keys(METRICS) as Metric[]
  ).map((value) => ({
    value,
    label: METRICS[value].tab,
    title: METRICS[value].title,
    hero: METRICS[value].hero,
    desc: METRICS[value].desc,
    total: overview?.products[value],
    previous: overview?.previous?.products[value],
  }));

  return (
    <PageColumn>
      {/* Заголовок и период разъезжаются по двум блокам только на телефоне:
          там период уезжает в липкую полосу, чтобы остаться под рукой после
          того, как заголовок уедет вверх. На широком экране он стоит там же,
          где стоял, — в одной строке с заголовком. */}
      <header className="-mb-2 flex flex-wrap items-start justify-between gap-4 md:mb-0">
        <div>
          <h1 className="text-[26px] font-bold leading-tight tracking-tight text-neutral-text md:text-4xl">
            Аналитика
          </h1>
          <p className="mt-1.5 text-[12.5px] text-neutral-text-secondary md:text-sm">
            {periodLabel(days)} · дни считаются по московскому времени
          </p>
        </div>
        <div className="hidden md:block">
          <SegmentedControl
            ariaLabel="Период"
            options={PERIODS}
            value={days}
            onChange={setDays}
          />
        </div>
      </header>

      <StickyBar>
        <SegmentedControl
          ariaLabel="Период"
          options={PERIODS}
          value={days}
          onChange={setDays}
          stretch
        />
      </StickyBar>

      {!companyId ? (
        <p className="rounded-xl border border-neutral-border bg-white px-8 py-12 text-center text-sm text-neutral-text-secondary">
          Профиль компании ещё не заполнен. Аналитика появится сразу после
          того, как вы его заполните.
        </p>
      ) : failed ? (
        <Unavailable onRetry={retry} />
      ) : !overview ? (
        <Skeleton />
      ) : blank ? (
        <NoData onWiden={() => setDays(90)} />
      ) : (
        <div
          className={`flex flex-col gap-6 transition-opacity ${
            busy ? "opacity-60" : ""
          }`}
          aria-busy={busy}
        >
          <DetailHero days={days} points={points} metrics={productMetrics} />

          <div className="grid items-start gap-6 lg:grid-cols-[1.35fr_1fr]">
            <Funnel steps={overview.funnel} orders={overview.orders} />
            <div className="flex flex-col gap-6">
              <ProfilePanel
                profile={overview.profile}
                bySource={overview.by_source}
              />
              <SourcesPanel bySource={overview.by_source} />
            </div>
          </div>

          <ContactsPanel
            contacts={contacts}
            methods={contactMethods}
            actions={contactActions}
            contactsClicks={overview.profile.contacts_clicks}
          />

          <AudiencePanel
            companyId={companyId}
            days={days}
            initial={initial.audience}
            initialCityNames={initial.cityNames}
          />

          {/* Товары и ролики — одна карточка с переключателем. Товары стоят
              первой вкладкой: это то, ради чего экран открывают. Вкладки
              роликов нет вовсе, пока ни одного не опубликовано, а вкладки
              статей у компании не будет никогда: статья принадлежит
              специалисту или редакции. */}
          <ObjectsCard
            items={items}
            summary={overview.products}
            sort={sort}
            onSort={setSort}
            videos={videos}
            video={overview.video_posts}
            videoSort={videoSort}
            onVideoSort={setVideoSort}
          />

          {/* Оговорка обязательна: события шлёт только мобильное приложение, веб
              не шлёт вовсе — поэтому счётчик просмотров на карточке товара
              всегда будет больше. Без этой строки первый же вопрос в поддержку
              будет про расхождение. */}
          <div className="flex items-start gap-2.5 rounded-xl border border-neutral-border bg-white px-4 py-3.5">
            <Icon name="mobile" className="shrink-0 text-[20px] text-neutral-text-secondary" />
            <p className="text-[12.5px] leading-relaxed text-neutral-text-secondary">
              {overview.data_source_note}. Здесь только то, что покупатели
              делали в приложении. Действия на сайте сюда не попадают. Данные
              обновляются раз в сутки, по московскому времени.
            </p>
          </div>
        </div>
      )}
    </PageColumn>
  );
}
