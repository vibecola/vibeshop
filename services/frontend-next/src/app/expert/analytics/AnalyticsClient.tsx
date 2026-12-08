"use client";

import { useCallback, useEffect, useRef, useState } from "react";

// Карточка контактов берётся у компании как есть: она не знает ни про заказы,
// ни про `useAnalyticsScope`, то есть ровно тот случай, когда общий компонент
// подходит без переделки. Вторая копия разошлась бы с первой на первом же
// новом канале связи.
import { ContactsPanel } from "@/components/analytics/BreakdownPanels";
import { DetailHero, type DetailMetric } from "@/components/analytics/DetailHero";
import { MetricChart } from "@/components/analytics/MetricChart";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { Unavailable, useFailureLog } from "@/components/analytics/States";
import { fetchCityNames, type BreakdownResponse, type Dimension } from "@/lib/analytics";
import { periodLabel } from "@/lib/format";
import { PillGroup } from "@/components/analytics/SegmentedControl";
import {
  DEFAULT_DAYS,
  PERIODS,
  PROFILE_METRICS,
  PROJECT_SCOPES,
  PROJECTS_METRICS,
  PROJECTS_PREVIEW_LIMIT,
  fetchArticles,
  fetchBreakdown,
  fetchOverview,
  fetchProjects,
  fetchTimeline,
  fetchVideos,
  type ArticleRow,
  type ArticleSort,
  type OverviewResponse,
  type ProfileMetric,
  type ProjectRow,
  type ProjectSort,
  type ProjectsMetric,
  type Scope,
  type TimelinePoint,
  type VideoContentRow,
  type VideoSort,
} from "@/lib/expert-analytics";

import { ObjectsCard } from "./ObjectsCard";
import {
  AudiencePanel,
  DataSourceNote,
  Funnel,
  NoData,
  PROFILE_FUNNEL_NOTES,
  PROJECTS_FUNNEL_NOTES,
  PageSkeleton,
  ProfilePanel,
  SourcesPanel,
} from "./ui";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Сводная аналитики специалиста.
 *
 * Всё грузится из браузера, первый кадр — скелетон. Это осознанно и то же
 * решение, что на портфолио: страница за авторизацией, краулеру её не видно, а
 * каждый переключённый период всё равно перезапрашивает те же ручки — ставить
 * первый из этих походов перед TTFB незачем.
 *
 * Порядок блоков задан вопросом, а не вёрсткой. Сверху портфолио: это то, что
 * специалист продвигает, и его график открывают ради ответа «идёт или не идёт».
 * У графика свой переключатель набора — все работы, проекты без товаров,
 * сборные интерьеры: работа, из которой можно собрать корзину, и работа,
 * которую только смотрят, ведут себя по-разному, а в одном ряду дают среднее,
 * по которому не видно ни одной из них.
 *
 * Дальше визитка большим числом («нашли ли меня самого»), две воронки, «как с
 * вами связываются», потом «откуда приходят» и «кто смотрит», и только затем
 * таблица работ: она отвечает «какая именно работа», а этот вопрос задают
 * вторым.
 *
 * Метрика графиков запроса не стоит вовсе: все её значения приходят в одной
 * точке таймлайна, а сравнение с прошлым периодом лежит внутри сводки. Набор
 * работ — наоборот, это другой список id, то есть новый поход на сервер.
 */
export function AnalyticsClient() {
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [sort, setSort] = useState<ProjectSort>("views");
  // Сортировки соседних вкладок той же карточки. Своя у каждой: списки разные,
  // и «больше всего открытий» у статьи не то же поле, что у работы.
  const [articleSort, setArticleSort] = useState<ArticleSort>("views");
  const [videoSort, setVideoSort] = useState<VideoSort>("views");
  const [audience, setAudience] = useState<Dimension>("city");
  // По каким объектам считать разрез. Раньше здесь был зашитый «profile», а
  // заголовок карточки обещал всё сразу: специалист, которого находят через
  // работы, а не через визитку, видел пустой блок.
  const [audienceScope, setAudienceScope] = useState<Scope>("profile");
  // Какой набор работ показывает график портфолио. Это не подпись, а другой
  // список id: сервер режет портфолио по наличию привязанных товаров, и смена
  // набора — новый поход за таймлайном.
  const [projectScope, setProjectScope] = useState<Scope>("projects");

  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [profilePoints, setProfilePoints] = useState<TimelinePoint[]>([]);
  const [projectPoints, setProjectPoints] = useState<TimelinePoint[]>([]);
  const [items, setItems] = useState<ProjectRow[]>([]);
  // Статьи и ролики. Врезки, а не разделы сводной: полный список живёт на своей
  // странице. Пустой массив значит «писать и снимать ещё нечего», и тогда блока
  // на экране нет вовсе: карточка «у вас нет статей» посреди аналитики читается
  // как поломка отчёта, а не как факт о кабинете.
  const [articles, setArticles] = useState<ArticleRow[]>([]);
  const [videos, setVideos] = useState<VideoContentRow[]>([]);
  const [breakdown, setBreakdown] = useState<BreakdownResponse | null>(null);
  // Три разреза одного нажатия: на какой контакт, каким каналом, что сделали.
  // Канал остаётся запасным вариантом для конкретного контакта — `contact_id`
  // шлют не все сборки, и без отката колонка была бы пустой у всех, кто ещё не
  // обновился.
  const [contacts, setContacts] = useState<BreakdownResponse | null>(null);
  const [contactMethods, setContactMethods] = useState<BreakdownResponse | null>(
    null,
  );
  const [contactActions, setContactActions] = useState<BreakdownResponse | null>(
    null,
  );
  const [cityNames, setCityNames] = useState<Record<string, string>>({});
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const log = useFailureLog();

  // Каждому запросу свой номер: ответ применяется, только если он последний.
  // Без этого быстрый щелчок «7 дней → 90 дней → 7 дней» мог бы закончиться
  // числами за 90 при выбранных семи, и на экране это выглядело бы как ошибка
  // в подсчётах, а не как гонка.
  const requestId = useRef(0);

  // Текущий выбор набора работ и сортировки — в ref, а не в зависимостях
  // `load`. Зависимостью он тянул бы за собой перезагрузку всего экрана на
  // каждое переключение таблетки; а зашитыми значениями («projects», «views»),
  // как было раньше, `load` спорил с эффектами ниже: при смене периода оба
  // запроса летели разом, и на экран попадал тот, кто ответил последним. Раз
  // через раз график «Сборных интерьеров» показывал все работы, а таблица
  // «Не открывают» — топ по открытиям, причём подписи оставались прежними.
  const scopeRef = useRef(projectScope);
  const sortRef = useRef(sort);
  const articleSortRef = useRef(articleSort);
  const videoSortRef = useRef(videoSort);

  const load = useCallback(
    async (nextDays: number) => {
      const id = ++requestId.current;
      // Чем этот поход считает график и врезку. Если человек успел переключить
      // набор или сортировку, пока грузился период, за них сходил уже свой
      // эффект, и класть на экран приехавшее сюда старое значение нельзя.
      const scope = scopeRef.current;
      const projectSort = sortRef.current;
      const articles = articleSortRef.current;
      const videos = videoSortRef.current;
      setBusy(true);
      try {
        const [
          data,
          profileTimeline,
          projectsTimeline,
          projects,
          contactList,
          methods,
          actions,
          articleList,
          videoList,
        ] = await Promise.all([
          // Прошлый период считается на сервере тем же запросом
          // (?compare=previous) — два похода за сдвинутыми окнами
          // разъезжались бы на границе суток.
          fetchOverview(nextDays),
          fetchTimeline(nextDays, "profile"),
          fetchTimeline(nextDays, scope),
          fetchProjects(nextDays, projectSort, {
            limit: PROJECTS_PREVIEW_LIMIT,
          }),
          // Разрезы контактов — украшение сводки: их неудача не должна уронить
          // экран с числами, поэтому она гасится здесь, а не поднимает `failed`.
          fetchBreakdown(nextDays, "contact", "profile").catch(() => null),
          fetchBreakdown(nextDays, "contact_method", "profile").catch(() => null),
          fetchBreakdown(nextDays, "contact_action", "profile").catch(() => null),
          // Статьи и ролики глушатся так же, как разрезы контактов: они врезки
          // сводной, и их неудача не должна уносить экран с числами портфолио.
          fetchArticles(nextDays, articles).catch(() => null),
          fetchVideos(nextDays, videos).catch(() => null),
        ]);
        if (id !== requestId.current) return;

        setOverview(data);
        setProfilePoints(profileTimeline.points ?? []);
        if (scopeRef.current === scope) {
          setProjectPoints(projectsTimeline.points ?? []);
        }
        if (sortRef.current === projectSort) setItems(projects.items ?? []);
        if (articleSortRef.current === articles) setArticles(articleList?.items ?? []);
        if (videoSortRef.current === videos) setVideos(videoList?.items ?? []);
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
    [log],
  );

  useEffect(() => {
    void load(days);
  }, [days, load]);

  // Разрез грузится своим эффектом, а не вместе со сводкой: смена признака
  // («города» → «устройства») меняет одну карточку, и перезапрашивать ради неё
  // весь экран значило бы мигать числами, которые не изменились.
  //
  // Его неудача не поднимает `failed`: разрез — украшение сводки, и терять
  // из-за него экран с числами нельзя.
  useEffect(() => {
    let cancelled = false;
    fetchBreakdown(days, audience, audienceScope)
      .then((data) => !cancelled && setBreakdown(data))
      .catch(() => !cancelled && setBreakdown(null));
    return () => {
      cancelled = true;
    };
  }, [days, audience, audienceScope]);

  useEffect(() => {
    if (audience !== "city" || Object.keys(cityNames).length) return;
    // Названия городов публичны и одни на всех: разрез отдаёт id, а имена
    // знает каталог. Тянем целиком и один раз за жизнь вкладки.
    fetchCityNames()
      .then(setCityNames)
      .catch(() => setCityNames({}));
  }, [audience, cityNames]);

  // Набор работ грузится своим эффектом, а не вместе со сводкой: он меняет один
  // график, и перезапрашивать ради него весь экран значило бы мигать числами,
  // которые не изменились.
  //
  // Эффект срабатывает и на смену периода — `days` ему нужен, чтобы запросить
  // выбранный набор за новые даты, — поэтому сначала сверяется с ref: если
  // набор тот же, за него уже сходил `load`, и второй запрос был бы гонкой с
  // ним. Сравнение с ref заодно заменяет прежний «пропустить первый прогон»:
  // на первом прогоне значения совпадают по построению.
  //
  // Сброс на «Все работы» при смене периода не делается намеренно: человек
  // выбрал набор, чтобы смотреть именно его, и период он переключает внутри
  // этого выбора.
  useEffect(() => {
    if (scopeRef.current === projectScope) return;
    scopeRef.current = projectScope;

    let cancelled = false;
    fetchTimeline(days, projectScope)
      .then((data) => !cancelled && setProjectPoints(data.points ?? []))
      .catch(() => !cancelled && setProjectPoints([]));
    return () => {
      cancelled = true;
    };
  }, [days, projectScope]);

  // То же и по той же причине для сортировки врезки работ.
  useEffect(() => {
    if (sortRef.current === sort) return;
    sortRef.current = sort;

    let cancelled = false;
    fetchProjects(days, sort, { limit: PROJECTS_PREVIEW_LIMIT })
      .then((data) => !cancelled && setItems(data.items ?? []))
      .catch((error) => {
        if (cancelled) return;
        log.failed(error);
        setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [days, sort, log]);

  // То же и по той же причине для сортировок статей и роликов. Неудача здесь,
  // как и при первой загрузке, не поднимает `failed`: это соседние вкладки одной
  // врезки, и терять из-за них экран с числами портфолио нельзя. Список
  // остаётся прежним — показать старый порядок честнее, чем пустую таблицу.
  useEffect(() => {
    if (articleSortRef.current === articleSort) return;
    articleSortRef.current = articleSort;

    let cancelled = false;
    fetchArticles(days, articleSort)
      .then((data) => !cancelled && setArticles(data.items ?? []))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [days, articleSort]);

  useEffect(() => {
    if (videoSortRef.current === videoSort) return;
    videoSortRef.current = videoSort;

    let cancelled = false;
    fetchVideos(days, videoSort)
      .then((data) => !cancelled && setVideos(data.items ?? []))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [days, videoSort]);

  // Заглушка «сервис недоступен» зовёт это сама по таймеру, поэтому промис
  // возвращается наружу: следующая проверка ставится после ответа на текущую,
  // а не поверх неё.
  const retry = useCallback(() => load(days), [load, days]);

  // «Данных нет» — это не «сервис лёг»: период просто пустой, и на экране
  // должно стоять предложение взять шире, а не кнопка «повторить».
  const blank =
    overview !== null &&
    overview.profile.card_impressions === 0 &&
    overview.profile.views === 0 &&
    overview.projects.card_impressions === 0 &&
    overview.projects.views === 0;

  const profileMetrics: DetailMetric<ProfileMetric>[] = (
    Object.keys(PROFILE_METRICS) as ProfileMetric[]
  ).map((value) => ({
    value,
    label: PROFILE_METRICS[value].tab,
    title: PROFILE_METRICS[value].title,
    hero: PROFILE_METRICS[value].hero,
    // Оговорка идёт за метрикой, а не стоит одна на блок: раньше под большим
    // числом всегда висело описание открытий профиля, и на чипе «Показы» текст
    // объяснял не то число, которое видно рядом.
    desc: PROFILE_METRICS[value].desc,
    total: overview?.profile[value],
    previous: overview?.previous?.profile[value],
  }));

  const projectMetrics = (Object.keys(PROJECTS_METRICS) as ProjectsMetric[]).map(
    (value) => ({
      value,
      label: PROJECTS_METRICS[value].tab,
      title: PROJECTS_METRICS[value].title,
    }),
  );

  return (
    <PageColumn>
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold leading-tight tracking-tight text-neutral-text md:text-4xl">
            Аналитика
          </h1>
          <p className="mt-1.5 text-sm text-neutral-text-secondary">
            {periodLabel(days)} · дни считаются по московскому времени
          </p>
        </div>
        <SegmentedControl
          ariaLabel="Период"
          options={PERIODS}
          value={days}
          onChange={setDays}
        />
      </header>

      {failed ? (
        <Unavailable onRetry={retry} />
      ) : !overview ? (
        <PageSkeleton />
      ) : blank ? (
        <NoData
          onWiden={() => setDays(90)}
          hasProjects={overview.projects.objects > 0}
          canWiden={days < 90}
        />
      ) : (
        <div
          className={`flex flex-col gap-6 transition-opacity ${busy ? "opacity-60" : ""}`}
          aria-busy={busy}
        >
          {/* Портфолио стоит первым: именно его продвигают, и именно его
              график открывают ради ответа «идёт или не идёт». Визитка ниже —
              она отвечает на второй вопрос, «нашли ли меня самого». */}
          <MetricChart
            title="Работы по дням"
            hint={
              PROJECT_SCOPES.find((option) => option.value === projectScope)
                ?.hint ?? ""
            }
            days={days}
            points={projectPoints}
            metrics={projectMetrics}
            filter={
              <PillGroup
                ariaLabel="Какие работы показывать"
                options={PROJECT_SCOPES}
                value={projectScope}
                onChange={setProjectScope}
              />
            }
          />

          <DetailHero
            days={days}
            points={profilePoints}
            metrics={profileMetrics}
          />

          <div className="grid items-start gap-6 lg:grid-cols-2">
            <Funnel
              // «До обращения», а не «до сообщения»: последний шаг это нажатие
              // на контакты, а нажимают в первую очередь на телефон. Обещать
              // сообщение там, где человек звонит, значит называть шаг чужим
              // словом.
              title="Путь до обращения"
              hint="Длина полосы показывает, сколько людей дошло с прошлого шага. Прочерк значит, что данных для процента пока мало."
              steps={overview.profile_funnel}
              notes={PROFILE_FUNNEL_NOTES}
              footer={
                <p className="text-[12.5px] leading-relaxed text-neutral-text-secondary">
                  Дальше нажатия на контакты разговор уходит в телефон или
                  мессенджер. Что было там, мы не видим. Поэтому шага «заказ» в
                  этой воронке нет.
                </p>
              }
            />
            <Funnel
              title="Путь по работам"
              hint="То же самое, но про карточки ваших работ в ленте и поиске."
              steps={overview.projects_funnel}
              notes={PROJECTS_FUNNEL_NOTES}
              footer={
                <p className="text-[12.5px] leading-relaxed text-neutral-text-secondary">
                  Последний шаг это избранное. Работу нельзя купить, и сохранить
                  её это самое сильное действие, которое у неё есть.
                </p>
              }
            />
          </div>

          {/* Сразу под воронками: воронка визитки заканчивается кликом по
              контактам, и «что именно сделали с контактом» — это её следующая
              строка, а не отдельная тема. Из всего экрана это единственное
              место, которое говорит специалисту, что поправить прямо сейчас:
              «раскрыли номер, но не позвонили» — про контакты в профиле, а не
              про фотографии работ. */}
          <ContactsPanel
            contacts={contacts}
            methods={contactMethods}
            actions={contactActions}
            contactsClicks={overview.profile.contacts_clicks}
          />

          <div className="grid items-start gap-6 lg:grid-cols-[1fr_1fr]">
            <ProfilePanel profile={overview.profile} />
            <div className="flex flex-col gap-6">
              <SourcesPanel bySource={overview.by_source} />
              <AudiencePanel
                dimension={audience}
                onDimension={setAudience}
                scope={audienceScope}
                onScope={setAudienceScope}
                data={breakdown}
                cityNames={cityNames}
              />
            </div>
          </div>

          {/* Работы, статьи и ролики — одна карточка с переключателем. Работы
              стоят первой вкладкой: портфолио это то, что специалист
              продвигает, а статья и ролик — то, чем он это подкрепляет.
              Вкладки статей и роликов нет вовсе, пока публиковать нечего. */}
          <ObjectsCard
            projects={items}
            summary={overview.projects}
            projectSort={sort}
            onProjectSort={setSort}
            articles={articles}
            articleSort={articleSort}
            onArticleSort={setArticleSort}
            videos={videos}
            videoSort={videoSort}
            onVideoSort={setVideoSort}
          />

          <DataSourceNote note={overview.data_source_note} />
        </div>
      )}
    </PageColumn>
  );
}
