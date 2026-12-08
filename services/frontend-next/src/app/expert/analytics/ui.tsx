"use client";

import Link from "next/link";

import { Icon } from "@/components/icons";
import { AndroidGlyph, AppleGlyph } from "@/components/site/StoreGlyphs";
import { BarList } from "@/components/analytics/BarList";
import { Card } from "@/components/analytics/Card";
import {
  LinkedRow,
  Num,
  Rate,
  TableShell,
  Th,
  TitleCell,
} from "@/components/analytics/content";
import {
  MobileObjectList,
  barShares,
  type MobileRowData,
  type Tone,
} from "@/components/analytics/MobileObjectList";
import { HintItem, InfoHint } from "@/components/analytics/InfoHint";
import { PillGroup } from "@/components/analytics/SegmentedControl";
import {
  breakdownRows,
  sourceHint,
  sourceRows,
  type BreakdownResponse,
  type Dimension,
} from "@/lib/analytics";
import { DASH, num, pct, pctOrDash, plural } from "@/lib/format";
import {
  PROJECT_TYPE_LABELS,
  WEAK_CTR,
  type BySource,
  type FunnelStep,
  type ProfileMetrics,
  type ProjectRow,
  type ProjectSort,
  type Scope,
} from "@/lib/expert-analytics";

/**
 * Блоки экрана аналитики специалиста.
 *
 * Своя копия воронки, таблицы и пустых состояний, а не компоненты из
 * `components/analytics/`: те знают про заказы, корзину и область ссылок
 * компании (`useAnalyticsScope`), которых здесь нет ни одного. Общее — карточка,
 * полоски, таблетки сортировки, подсказка, график — берётся оттуда как есть.
 */

/** Ниже этой доли шаг воронки подсвечивается: узкое место видно глазом. */
const WEAK_RATE = 0.05;

/* -------------------------------------------------------------------------- */
/* Воронка                                                                    */
/* -------------------------------------------------------------------------- */

export function Funnel({
  title,
  hint,
  steps,
  notes,
  footer,
}: {
  title: string;
  hint: string;
  steps: FunnelStep[];
  /** Что значит шаг, человеческим языком. Сервер шлёт короткий label, не текст. */
  notes: Record<string, string>;
  footer?: React.ReactNode;
}) {
  return (
    <Card title={title} hint={hint}>
      <div className="mt-5 flex flex-col gap-3.5">
        {steps.map((step, index) => {
          const rate = step.rate_from_previous;
          const first = index === 0;
          // Минимум 1.2%, иначе доля вроде 0,3% рисуется пустотой и шаг
          // выглядит отсутствующим, а не маленьким.
          const width = first ? 100 : rate === null ? 0 : Math.max(rate * 100, 1.2);
          const weak = rate !== null && rate < WEAK_RATE;

          return (
            <div key={step.key}>
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-sm font-bold text-neutral-text">{step.label}</span>
                <span className="text-lg font-bold text-neutral-text">
                  {num(step.value)}
                </span>
              </div>
              <div className="mt-1.5 h-2.5 overflow-hidden rounded-full bg-[#f0f2f4]">
                <div
                  className={`h-full rounded-full transition-[width] duration-drift ${
                    first ? "bg-[#c7d3de]" : weak ? "bg-[#e5a13b]" : "bg-primary"
                  }`}
                  style={{ width: `${width}%` }}
                />
              </div>
              <p className="mt-1.5 text-[12.5px] leading-snug text-neutral-text-secondary">
                {first
                  ? notes[step.key]
                  : rate === null
                    ? "Считать не от чего: на прошлом шаге слишком мало событий."
                    : `${pct(rate)} ${notes[step.key] ?? ""}`}
              </p>
            </div>
          );
        })}
      </div>
      {steps.some(
        (step, index) =>
          index > 0 &&
          step.rate_from_previous !== null &&
          step.rate_from_previous < WEAK_RATE,
      ) ? (
        <p className="mt-4 text-[12.5px] leading-relaxed text-neutral-text-secondary">
          Оранжевым отмечены шаги, где до следующего доходит меньше пяти человек
          из ста. Обычно там и теряют больше всего.
        </p>
      ) : null}
      {footer ? (
        <div className="mt-5 border-t border-[#f0f2f4] pt-4">{footer}</div>
      ) : null}
    </Card>
  );
}

export const PROFILE_FUNNEL_NOTES: Record<string, string> = {
  card_impressions:
    "Сколько раз ваша карточка попалась людям на глаза в ленте и поиске. Это ещё не интерес: вас просто увидели в списке.",
  views: "из тех, кто увидел карточку, открыли профиль",
  contacts_clicks: "из тех, кто открыл профиль, нажали на контакты",
};

export const PROJECTS_FUNNEL_NOTES: Record<string, string> = {
  card_impressions:
    "Сколько раз карточки ваших работ попались людям на глаза. Это ещё не интерес, работу просто увидели.",
  views: "из тех, кто увидел карточку, открыли работу",
  favorites_added: "из тех, кто открыл работу, сохранили её в избранное",
};

/* -------------------------------------------------------------------------- */
/* Визитка: числа профиля                                                     */
/* -------------------------------------------------------------------------- */

type Row = {
  key: string;
  label: string;
  hint: string;
  value: string;
  tone?: "muted" | "accent";
};

export function ProfilePanel({
  profile,
}: {
  profile: ProfileMetrics | undefined;
}) {
  const ctr = pct(profile?.ctr);
  // Блока нет вовсе, пока не было ни одного дня с устройствами, — то же
  // правило, что у компании в `ProfilePanel.Reach`. Крупный ноль в этом месте
  // ничего не объясняет, а читается как поломка.
  const uniques = profile?.uniques ?? null;
  const reach = uniques && uniques.devices_per_day_max > 0 ? uniques : null;

  const rows: Row[] = [
    {
      key: "impressions",
      label: "Показы карточки",
      hint: "в ленте и поиске специалистов",
      value: num(profile?.card_impressions),
    },
    {
      key: "views",
      label: "Открытия профиля",
      hint: "зашли внутрь и увидели работы",
      value: num(profile?.views),
    },
    {
      key: "ctr",
      label: "Открывают",
      hint: ctr
        ? "сколько показов заканчивается открытием"
        : "показов пока мало, чтобы считать",
      value: ctr ?? DASH,
      tone: ctr ? undefined : "muted",
    },
    {
      key: "contacts",
      label: "Клики по контактам",
      hint: "телефон, мессенджер или сайт",
      value: num(profile?.contacts_clicks),
      tone: "accent",
    },
    {
      key: "favorites",
      label: "Добавили в избранное",
      hint: "сохранили ваш профиль",
      value: num(profile?.favorites_added),
    },
    {
      // Именно нажатия на кнопку, и подпись обязана говорить ровно это. Куда
      // ушла ссылка, мы знать не можем: в событии лежит выбранный пункт
      // системного меню, а не адресат и не факт доставки.
      key: "shares",
      label: "Нажали «поделиться»",
      hint: "куда ушла ссылка, мы не знаем",
      value: num(profile?.shares),
    },
  ];

  return (
    <Card
      title="Ваша визитка"
      hint="Что происходило с вашей карточкой: увидели, открыли, нажали на контакты."
    >
      <div className="mt-4 flex flex-col">
        {rows.map((row) => (
          <div
            key={row.key}
            className="flex items-baseline justify-between gap-3 border-b border-[#f6f7f8] py-2.5 last:border-0"
          >
            <div className="min-w-0">
              <p className="text-sm font-bold text-neutral-text">{row.label}</p>
              <p className="mt-0.5 text-xs text-neutral-text-secondary">{row.hint}</p>
            </div>
            <span
              className={`shrink-0 text-lg font-bold ${
                row.tone === "muted"
                  ? "text-[#9aa7b4]"
                  : row.tone === "accent"
                    ? "text-primary"
                    : "text-neutral-text"
              }`}
            >
              {row.value}
            </span>
          </div>
        ))}
      </div>

      {/* Заголовок, подсказка и подпись под числом — те же, что у компании в
          `components/analytics/ProfilePanel.tsx`. Метрика одна и та же, и два
          разных названия у неё («людей» тут, «устройств» там) заставляли бы
          человека, у которого есть и кабинет компании, и кабинет специалиста,
          выяснять, чем они отличаются. Не отличаются ничем. */}
      {reach ? (
        <div className="mt-4 rounded-lg bg-[#f9fafb] p-4">
          <p className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
            Разных людей в день
            <InfoHint label="Что такое «разных людей в день»">
              Сколько <b>разных людей</b> за сутки открывали ваш профиль, а не
              сколько раз его открыли. Один человек, зашедший пять раз,
              считается один раз.
              <br />
              <br />
              Считаем по устройствам, поэтому <b>гости тоже попадают</b>:
              входить в аккаунт не нужно. Обратная сторона в том, что телефон и
              планшет одного человека дают двоих. Число скорее чуть завышено,
              чем занижено.
              <br />
              <br />
              Событий с сайта здесь нет: их шлёт только приложение.
            </InfoHint>
          </p>
          <div className="mt-1.5 flex items-baseline gap-3">
            <span className="text-2xl font-bold text-neutral-text">
              {reach.devices_per_day_avg.toLocaleString("ru-RU", {
                maximumFractionDigits: 1,
              })}
            </span>
            <span className="text-[13px] font-bold text-neutral-text-secondary">
              в среднем за сутки, больше всего{" "}
              {num(reach.devices_per_day_max)}
            </span>
          </div>
          <p className="mt-1.5 text-xs leading-relaxed text-neutral-text-secondary">
            Больше всего это самый людный день внутри периода. Числа за весь
            период тут нет. Если сложить дни, один человек посчитается столько
            раз, сколько дней он заходил.
          </p>
        </div>
      ) : null}
    </Card>
  );
}

/* -------------------------------------------------------------------------- */
/* Откуда приходят                                                            */
/* -------------------------------------------------------------------------- */

export function SourcesPanel({
  bySource,
  action = "view",
  title = "Откуда приходят в профиль",
  hint = "Через какие экраны приложения открывали ваш профиль.",
}: {
  bySource: BySource | undefined;
  action?: string;
  title?: string;
  hint?: string;
}) {
  const rows = sourceRows(bySource, action);

  return (
    <Card
      title={title}
      hint={hint}
      titleHint={
        rows.length ? (
          <InfoHint label="Что значат источники">
            {rows.slice(0, 8).map((row) => {
              const explain = sourceHint(row.key === "—" ? "" : row.key);
              return explain ? (
                <HintItem key={row.key} term={row.label}>
                  {explain}
                </HintItem>
              ) : null;
            })}
          </InfoHint>
        ) : null
      }
    >
      <div className="mt-5">
        <BarList
          rows={rows}
          empty="За этот период открытий с известным источником не было."
        />
      </div>
    </Card>
  );
}

/* -------------------------------------------------------------------------- */
/* Аудитория                                                                  */
/* -------------------------------------------------------------------------- */

const AUDIENCE_TABS: { value: Dimension; label: string }[] = [
  { value: "city", label: "Города" },
  { value: "platform", label: "Устройства" },
];

/**
 * По каким объектам считать разрез.
 *
 * Переключатель, а не зашитый профиль: раньше блок всегда спрашивал `profile`,
 * а заголовок обещал всё сразу — специалист с одной работой в ленте и пустой
 * визиткой видел «событий не было» и читал это как поломку. У компании ровно
 * такой же переключатель, только объектов там три.
 */
const AUDIENCE_SCOPES: { value: Scope; label: string }[] = [
  { value: "profile", label: "Визитка" },
  { value: "projects", label: "Работы" },
];

const AUDIENCE_HINT: Record<string, string> = {
  city: "Город берётся тот, что человек выбрал в приложении, а не по геолокации. У кого он не выбран, события идут без города.",
  platform: "С какого устройства смотрели. Веб аналитику не шлёт вовсе, поэтому его здесь и не видно.",
};

/**
 * Значок платформы рядом с подписью.
 *
 * Логотипы, а не значки Material Symbols: в наборе их нет и не будет — это
 * чужие торговые знаки. Берём те же контуры, что стоят на кнопках сторов, чтобы
 * «iPhone и iPad» здесь и «App Store» на скачивании читались одним знаком.
 * Незнакомое значение остаётся без значка: рисовать «прочее» нечем.
 */
function platformGlyph(value: string): React.ReactNode {
  if (value === "ios") return <AppleGlyph className="size-full" />;
  if (value === "android") return <AndroidGlyph className="size-full" />;
  return null;
}

export function AudiencePanel({
  dimension,
  onDimension,
  scope,
  onScope,
  data,
  cityNames,
}: {
  dimension: Dimension;
  onDimension: (dimension: Dimension) => void;
  scope: Scope;
  onScope: (scope: Scope) => void;
  data: BreakdownResponse | null;
  cityNames: Record<string, string>;
}) {
  const rows = breakdownRows(data?.total, dimension, cityNames).map((row) =>
    dimension === "platform"
      ? { ...row, icon: platformGlyph(row.key === "—" ? "" : row.key) }
      : row,
  );

  return (
    <Card
      title="Кто вас смотрит"
      hint={AUDIENCE_HINT[dimension] ?? ""}
      aside={
        <PillGroup
          ariaLabel="По городам или по устройствам"
          options={AUDIENCE_TABS}
          value={dimension}
          onChange={onDimension}
        />
      }
    >
      <div className="mt-4">
        <PillGroup
          ariaLabel="По каким объектам"
          options={AUDIENCE_SCOPES}
          value={scope}
          onChange={onScope}
        />
      </div>

      <div className="mt-5">
        <BarList
          rows={rows}
          empty="За этот период по этим объектам событий с таким признаком не было."
        />
      </div>

      <p className="mt-4 text-[12.5px] leading-relaxed text-neutral-text-secondary">
        Города и устройства считаются отдельно друг от друга. Поэтому узнать,
        сколько показов было из Казани именно на iPhone, здесь нельзя.
      </p>
    </Card>
  );
}

/* -------------------------------------------------------------------------- */
/* Таблица работ                                                              */
/* -------------------------------------------------------------------------- */

/**
 * Строки таблицы работ — одни и те же во врезке на сводной и на полном списке.
 *
 * Ячейки, строка и каркас берутся из `components/analytics/content.tsx`, где
 * ими же собраны статьи и ролики. Своя вёрстка здесь была своей ровно до тех
 * пор, пока три списка стояли в трёх разных карточках: на сводной они теперь в
 * одной, под переключателем, и собранные по-разному разъезжались бы отступами
 * прямо на глазах у человека, переключающего вкладку.
 *
 * Пустое состояние сюда не входит намеренно: «ничего не нашлось по запросу» и
 * «таких работ нет» — разные тексты, и знает их только вызывающий.
 */
/**
 * Какое поле становится большим числом строки на телефоне. Обе
 * «диагностические» сортировки показывают ту же долю, что и прямая: «не
 * открывают» — тот же CTR, только снизу вверх. `unseen` показывает показы, и
 * ноль там настоящий.
 */
const BIG: Record<ProjectSort, { field: "views" | "card_impressions" | "ctr"; label: string }> = {
  views: { field: "views", label: "Открытий" },
  card_impressions: { field: "card_impressions", label: "Показов" },
  ctr: { field: "ctr", label: "Открывают" },
  low_ctr: { field: "ctr", label: "Открывают" },
  unseen: { field: "card_impressions", label: "Показов" },
};

function ctrTone(value: number | null): Tone | undefined {
  if (value === null) return "muted";
  return value < WEAK_CTR ? "weak" : undefined;
}

export function ProjectRows({
  items,
  sort = "views",
}: {
  items: ProjectRow[];
  /**
   * Чем список отсортирован. На широком экране это ничего не меняет — там
   * видны все колонки сразу; на телефоне именно сортировка решает, какое
   * число станет крупным и чем его подписать.
   */
  sort?: ProjectSort;
}) {
  const { field, label } = BIG[sort];
  const unseen = sort === "unseen";
  const bars = barShares(
    items.map((item) => (field === "views" ? item.views : item.card_impressions)),
    field !== "ctr" && !unseen,
  );
  const shows = (item: ProjectRow) => plural(item.card_impressions, "показ", "показа", "показов");
  const opens = (item: ProjectRow) => plural(item.views, "открытие", "открытия", "открытий");
  const mobileRows: MobileRowData[] = items.map((item, index) => ({
    key: item.project_id,
    thumb: item.thumbnail_url ? (
      // eslint-disable-next-line @next/next/no-img-element
      <img src={item.thumbnail_url} alt="" loading="lazy" className="size-full object-cover" />
    ) : (
      <Icon name="image" className="text-[22px]" />
    ),
    name: item.name ?? `Работа #${item.project_id}`,
    sub: unseen
      ? `показов не было${item.is_published ? "" : " · черновик"}`
      : field === "views"
        ? `${shows(item)} · ${pctOrDash(item.ctr)} открывают`
        : field === "card_impressions"
          ? `${opens(item)} · ${pctOrDash(item.ctr)} открывают`
          : `${shows(item)} · ${opens(item)}`,
    big: field === "ctr" ? pctOrDash(item.ctr) : num(item[field]),
    bigTone: field === "ctr" ? ctrTone(item.ctr) : undefined,
    bar: bars[index],
    cells: [
      { label: "Показы", value: num(item.card_impressions) },
      { label: "Открытия", value: num(item.views) },
      { label: "Открывают", value: pctOrDash(item.ctr), tone: ctrTone(item.ctr) },
      { label: "В избранное", value: num(item.favorites_added) },
      { label: "Поделились", value: num(item.shares) },
      { label: "Статус", value: item.is_published ? "Опубликована" : "Черновик" },
    ],
    href: `/expert/analytics/projects/${item.project_id}`,
  }));

  return (
    <TableShell
      minWidth={760}
      phone={
        <MobileObjectList
          // Раскрытая строка закрывается при смене сортировки: список
          // пересобирается в другом порядке.
          key={sort}
          columnLabel="Работа"
          valueLabel={label}
          rows={mobileRows}
          openLabel="Открыть карточку"
        />
      }
      head={
        <>
          <Th align="left">Работа</Th>
          <Th>Показы</Th>
          <Th>Открытия</Th>
          <Th>Открывают</Th>
          <Th>В избранное</Th>
          <Th>Поделились</Th>
        </>
      }
    >
      {items.map((item) => (
        <LinkedRow
          key={item.project_id}
          href={`/expert/analytics/projects/${item.project_id}`}
        >
          <TitleCell
            href={`/expert/analytics/projects/${item.project_id}`}
            cover={item.thumbnail_url}
            icon="image"
            title={item.name ?? `Работа #${item.project_id}`}
            meta={<ProjectMeta project={item} />}
          />
          <Num value={item.card_impressions} muted />
          <Num value={item.views} />
          {/* Оранжевым отмечается доля ниже порога: под таблицей это объяснено
              словами, и объяснение рисуется только когда такая строка есть. */}
          <Rate value={item.ctr} weakBelow={WEAK_CTR} />
          <Num value={item.favorites_added} />
          <Num value={item.shares} />
        </LinkedRow>
      ))}
    </TableShell>
  );
}

/**
 * Подпись под названием работы: тип, число товаров, статус.
 *
 * «Черновик» здесь важнее, чем кажется: у черновика показов не бывает вовсе, и
 * без пометки нулевая строка читалась бы как «работу перестали показывать».
 */
export function ProjectMeta({ project }: { project: ProjectCardLike }) {
  const parts: string[] = [];
  if (project.type) parts.push(PROJECT_TYPE_LABELS[project.type]);
  if (project.product_count > 0) {
    parts.push(plural(project.product_count, "товар", "товара", "товаров"));
  }

  return (
    <>
      <span className="truncate">{parts.join(" · ") || "Без типа"}</span>
      {!project.is_published ? (
        <span className="shrink-0 rounded bg-[#f0f2f4] px-1.5 py-0.5 text-[11px] font-bold text-neutral-text-secondary">
          Черновик
        </span>
      ) : null}
    </>
  );
}

type ProjectCardLike = {
  type: ProjectRow["type"];
  product_count: number;
  is_published: boolean;
};

/**
 * Почему список пуст — по выбранной сортировке.
 *
 * Порог значимости сервер применяет ТОЛЬКО к сортировкам по долям (`ctr` и
 * `low_ctr`): для «больше всего открытий» и «чаще показывают» он прятал бы
 * работы, у которых показов мало, а открытий достаточно. Раньше один текст про
 * порог стоял на всех сортировках сразу и объяснял пустой список причиной,
 * которой в этом случае не было: на самом деле событий не было вовсе.
 *
 * Экспортируется, потому что тот же список живёт на отдельной странице
 * `projects/`, а два текста про одну пустоту разъехались бы на первой же
 * правке.
 */
export function emptyText(sort: ProjectSort): string {
  if (sort === "unseen") {
    return "Работ без показов за период нет: портфолио показывали целиком.";
  }
  if (sort === "ctr" || sort === "low_ctr") {
    return "Сюда попадают работы, которые показывали достаточно часто, иначе проценты в строке ничего не значат. Пока таких нет.";
  }
  return "За этот период по вашим работам событий не было. Числа появятся через день-два после первых показов в ленте и поиске.";
}

/* -------------------------------------------------------------------------- */
/* Пустые состояния                                                           */
/* -------------------------------------------------------------------------- */

function Placeholder({
  icon,
  title,
  text,
  children,
}: {
  icon: "analytics" | "home_work" | "search_off" | "error";
  title: string;
  text: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-neutral-border bg-white px-8 py-12 text-center">
      <Icon name={icon} className="text-[44px] text-neutral-text-secondary" />
      <h2 className="text-xl font-bold text-neutral-text">{title}</h2>
      <p className="max-w-[520px] text-sm leading-relaxed text-neutral-text-secondary">
        {text}
      </p>
      {children}
    </div>
  );
}

/**
 * «Данных за период нет» — это не «сервис лёг».
 *
 * Отдельно от заглушки недоступности: там страница сама перепроверяет связь, а
 * здесь предлагать «повторить» нечего — повторный запрос вернёт тот же пустой
 * период.
 */
export function NoData({
  onWiden,
  hasProjects,
  canWiden,
}: {
  onWiden: () => void;
  /** Портфолио пустое — тогда первый совет не «взять период шире». */
  hasProjects: boolean;
  /** Период уже самый широкий — расширять нечего, и кнопки быть не должно. */
  canWiden: boolean;
}) {
  return (
    <Placeholder
      icon="analytics"
      title="За этот период данных ещё нет"
      text={
        hasProjects
          ? "Аналитика считает действия людей в мобильном приложении. Числа появятся через день-два после того, как ваш профиль и работы начнут показываться в ленте и поиске."
          : "Пока в портфолио нет ни одной работы, показывать в ленте нечего. Добавьте проект. Числа появятся через день-два после первых показов."
      }
    >
      <div className="mt-2 flex flex-wrap justify-center gap-2">
        <a
          href="/expert/portfolio"
          className="flex h-10 items-center rounded-lg bg-primary px-5 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
        >
          {hasProjects ? "Открыть портфолио" : "Добавить работу"}
        </a>
        {/* Кнопка исчезает на самом широком периоде: нажатие на неё там ничего
            не меняло, и человек читал это как поломку, а не как «шире некуда». */}
        {canWiden ? (
          <button
            type="button"
            onClick={onWiden}
            className="h-10 rounded-lg border-[1.5px] border-neutral-border px-5 text-sm font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text"
          >
            Посмотреть 90 дней
          </button>
        ) : null}
      </div>
    </Placeholder>
  );
}

export function NotFound({ text }: { text: string }) {
  return (
    <Placeholder icon="search_off" title="Работа не найдена" text={text}>
      <Link
        href="/expert/analytics/projects"
        className="mt-2 flex h-10 items-center rounded-lg border-[1.5px] border-neutral-border px-5 text-sm font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text"
      >
        Ко всем работам
      </Link>
    </Placeholder>
  );
}

/* -------------------------------------------------------------------------- */
/* Скелетоны                                                                  */
/* -------------------------------------------------------------------------- */

/**
 * Первый кадр сводной. Сервер здесь не рисует ни одного числа — страница за
 * авторизацией, краулеру её не видно, и ставить поход в api-server перед TTFB
 * незачем; всё равно каждый переключённый период перезапрашивает то же самое.
 */
export function PageSkeleton() {
  return (
    <div className="flex flex-col gap-6" aria-hidden="true">
      <div className="animate-pulse rounded-xl border border-neutral-border bg-white p-6">
        <div className="h-3.5 w-[220px] rounded bg-gray-200" />
        <div className="mt-4 h-13 w-[260px] rounded-lg bg-gray-200" />
        <div className="mt-6 h-[220px] rounded-lg bg-[#eef0f2]" />
      </div>
      <div className="grid gap-6 lg:grid-cols-[1.35fr_1fr]">
        <div className="h-[360px] animate-pulse rounded-xl border border-neutral-border bg-white" />
        <div className="h-[360px] animate-pulse rounded-xl border border-neutral-border bg-white" />
      </div>
      <div className="h-[320px] animate-pulse rounded-xl border border-neutral-border bg-white" />
    </div>
  );
}

/** Первый кадр списка работ и страницы одной работы. */
export function SectionSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="flex flex-col gap-6" aria-hidden="true">
      <div className="h-[300px] animate-pulse rounded-xl border border-neutral-border bg-white" />
      {Array.from({ length: rows }, (_, index) => (
        <div
          key={index}
          className="h-[180px] animate-pulse rounded-xl border border-neutral-border bg-white"
        />
      ))}
    </div>
  );
}

/**
 * Оговорка про источник данных. Обязательна везде, где показаны эти числа:
 * события шлёт только мобильное приложение, веб не шлёт вовсе — поэтому
 * счётчик на карточке всегда будет больше. Без этой строки первый же вопрос в
 * поддержку будет про расхождение.
 */
export function DataSourceNote({ note }: { note: string }) {
  return (
    <div className="flex items-start gap-2.5 rounded-xl border border-neutral-border bg-white px-4 py-3.5">
      <Icon name="mobile" className="shrink-0 text-[20px] text-neutral-text-secondary" />
      <p className="text-[12.5px] leading-relaxed text-neutral-text-secondary">
        {note}. Здесь только то, что люди делали в приложении. Действия на сайте
        сюда не попадают. Данные обновляются раз в сутки, по московскому времени.
      </p>
    </div>
  );
}
