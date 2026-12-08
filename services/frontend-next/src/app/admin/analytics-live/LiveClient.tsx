"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { FilterField, FiltersButton, FiltersSheet } from "@/components/admin/FiltersSheet";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import {
  ENTITY_LABELS,
  FEED_CAPACITY,
  MAX_RECENT,
  POLL_INTERVAL_MS,
  WINDOWS,
  actionLabel,
  deliveryLag,
  entityLabel,
  feedAge,
  fetchLive,
  formatMoscowTime,
  formatSeconds,
  isServiceDown,
  type LiveEvent,
  type LiveReport,
} from "@/lib/analytics-live";
import { DASH, num } from "@/lib/format";

import { ACTION_OPTIONS, Dimension, Empty, Feed, GroupsByEntity, Metric, Sparkline, TopEntities } from "./ui";

/**
 * Живой поток событий — /admin/analytics-live.
 *
 * Экран для проверки приложения: нажали в сборке — увидели событие здесь.
 * Читает сырую таблицу событий за последние минуты (см. `src/lib/analytics-
 * live.ts`), а не дневные агрегаты кабинета, и поэтому показывает то, что
 * агрегат выбрасывает: нагрузочные события и незачтённые антинакруткой.
 *
 * **Опрос цепочкой `setTimeout`, а не `setInterval`.** Интервал ставит
 * следующий запрос независимо от того, ответил ли предыдущий: стоит ответу
 * начать приходить за две секунды, и запросы пойдут внахлёст, а лента начнёт
 * собираться из ответов, пришедших не в том порядке. Цепочка ждёт ответ и
 * только потом заводит следующий тик.
 *
 * **Лента приезжает курсором, сводка — целиком.** `after_id` — id последнего
 * показанного события: каждую секунду перечитывать все пятьсот строк окна
 * незачем, новых из них обычно единицы. Сводка и разрезы, наоборот, считаются
 * за всё окно заново — это скользящее окно, и его хвост уходит из периода сам
 * собой.
 *
 * **Скрытая вкладка не опрашивает.** Страницу оставляют открытой на весь день,
 * а секундный опрос в фоне — это тысячи запросов ни для кого. Возврат на
 * вкладку начинает опрос немедленно, не дожидаясь тика.
 */

/** Первый запрос тянет хвост окна, дальше — только новое. */
const FIRST_PAGE = 100;

/** Сколько новых строк забирать за тик. Потолок ручки — MAX_RECENT. */
const TICK_PAGE = MAX_RECENT;

const ENTITY_OPTIONS = Object.entries(ENTITY_LABELS).map(([value, label]) => ({ value, label }));

/** Полосок в посекундной гистограмме: на телефоне вдвое меньше, чтобы каждая была не уже 3px. */
const SPARK_DEPTH = 120;
const SPARK_DEPTH_PHONE = 60;

export function LiveClient() {
  const phone = usePhone();
  const [windowSeconds, setWindowSeconds] = useState<number>(300);
  const [entityType, setEntityType] = useState("");
  const [action, setAction] = useState("");
  const [paused, setPaused] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);

  const [report, setReport] = useState<LiveReport | null>(null);
  const [feed, setFeed] = useState<LiveEvent[]>([]);
  const [down, setDown] = useState(false);
  const [error, setError] = useState("");
  const [firstLoad, setFirstLoad] = useState(true);

  // Курсор ленты живёт в ref, а не в состоянии: он меняется на каждом ответе, и
  // будь он состоянием, каждое его изменение пересобирало бы функцию опроса и
  // перезапускало цикл.
  const cursor = useRef(0);
  // Номер набора фильтров: ответ, отправленный до переключения окна, приходит
  // уже к другому экрану, и его нужно выбросить, а не подмешать в новую ленту.
  const generation = useRef(0);

  // Смена окна или фильтра начинает наблюдение заново: лента, собранная под
  // прошлый фильтр, к новому отношения не имеет, и курсор от неё тоже.
  useEffect(() => {
    generation.current += 1;
    cursor.current = 0;
    setFeed([]);
    setReport(null);
    setFirstLoad(true);
  }, [windowSeconds, entityType, action]);

  // `alive` — жив ли ещё цикл, который затеял этот запрос. Ответ, пришедший
  // после остановки цикла (размонтирование, пауза, смена фильтра), применять
  // нельзя: его строки лягут в ленту, которую уже наполняет другой цикл.
  const poll = useCallback(async (alive: () => boolean = () => true) => {
    const mine = generation.current;
    try {
      const data = await fetchLive({
        windowSeconds,
        entityType,
        action,
        afterId: cursor.current,
        recent: cursor.current === 0 ? FIRST_PAGE : TICK_PAGE,
      });
      if (!alive() || mine !== generation.current) return;

      setReport(data);
      setDown(false);
      setError("");
      setFirstLoad(false);

      if (data.recent.length > 0) {
        // Ответ отсортирован по id вниз — свежие первыми. Именно в таком
        // порядке лента и рисуется, так что разворачивать пачку не нужно;
        // достаточно поставить её перед уже показанным.
        cursor.current = Math.max(cursor.current, ...data.recent.map((e) => e.id));
        setFeed((prev) => {
          // Слияние по id, а не простое склеивание. Курсор — не гарантия
          // уникальности: в dev React прогоняет эффект дважды, и два цикла
          // стартуют с нулевым курсором, получая одну и ту же первую пачку;
          // тот же эффект даст любой ответ, пришедший внахлёст. Дубль в ленте —
          // это не «строка нарисовалась дважды», а одинаковый key у двух
          // элементов, после чего React перестаёт отвечать за то, какая из них
          // на экране.
          const known = new Set(prev.map((event) => event.id));
          const fresh = data.recent.filter((event) => !known.has(event.id));
          if (fresh.length === 0) return prev;
          return [...fresh, ...prev].slice(0, FEED_CAPACITY);
        });
      }
    } catch (err) {
      if (!alive() || mine !== generation.current) return;
      // Экран не гасится: числа на нём остаются последними известными, а рядом
      // встаёт признак, что поток сейчас не читается. Секундный опрос
      // продолжается — сбой аналитики обычно короче, чем пауза человека.
      if (isServiceDown(err)) {
        setDown(true);
      } else {
        setError((err as Error).message || "Не удалось прочитать поток событий.");
      }
      setFirstLoad(false);
    }
  }, [action, entityType, windowSeconds]);

  // Цикл опроса. Живёт одной цепочкой таймеров на весь срок жизни экрана;
  // перезапускается при смене фильтров и при паузе.
  useEffect(() => {
    if (paused) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const tick = async () => {
      if (stopped) return;
      // Вкладка в фоне — тик пропускается целиком, вместе с запросом: считать
      // некому, а очередь запросов копилась бы весь день.
      if (typeof document === "undefined" || document.visibilityState === "visible") {
        await poll(() => !stopped);
      }
      if (!stopped) timer = setTimeout(() => void tick(), POLL_INTERVAL_MS);
    };

    void tick();

    // Возврат на вкладку не ждёт следующего тика: человек вернулся именно
    // затем, чтобы увидеть свежее состояние.
    const onVisible = () => {
      if (document.visibilityState === "visible" && !stopped) void poll(() => !stopped);
    };
    document.addEventListener("visibilitychange", onVisible);

    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [paused, poll]);

  const age = feedAge(report);
  const lag = deliveryLag(report);
  const perSecond = useMemo(() => {
    if (!report || report.window_seconds <= 0) return null;
    return report.events / report.window_seconds;
  }, [report]);

  // «Поток идёт» — не про наличие событий за окно, а про свежесть последнего:
  // за пять минут могло приехать тысяча событий и ни одного за последнюю
  // минуту, и это ровно тот случай, ради которого экран открывают.
  const live = age !== null && age < 15;

  // Дисклеймер один на оба дерева: на телефоне он уезжает под спойлер, потому
  // что девять строк текста отодвигали строку состояния за первый экран.
  const disclaimer = (
    <p className="text-xs leading-relaxed text-neutral-text-secondary">
      Числа на этой странице не совпадают с кабинетом компании, и так задумано. Кабинет
      считает дневные агрегаты — сутки по Москве, без нагрузочных и незачтённых событий.
      Здесь сырьё как есть, за окно в несколько минут: видно всё, что доехало, включая то,
      что агрегат потом отбросит. Событие появляется тут не мгновенно: воркер аналитики
      забирает очередь пачками, и несколько секунд задержки — нормальная работа, а не
      потеря.
    </p>
  );

  const filtersCount = (entityType ? 1 : 0) + (action ? 1 : 0);
  const resetFilters = () => {
    setEntityType("");
    setAction("");
  };

  return (
    <AdminPage
      title="Живой поток событий"
      description="Сырьё аналитики за последние минуты: что приложение прислало прямо сейчас"
      actions={
        <div className="flex w-full flex-col items-start gap-2 self-start sm:w-auto sm:items-end sm:self-auto">
          <SegmentedControl
            options={WINDOWS}
            value={windowSeconds}
            onChange={setWindowSeconds}
            ariaLabel="Окно наблюдения"
            stretch
          />
          <button
            type="button"
            onClick={() => setPaused((prev) => !prev)}
            className="inline-flex h-10 items-center gap-1.5 rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50"
          >
            <Icon name={paused ? "play_arrow" : "pause"} className="text-lg" />
            {paused ? "Продолжить" : "Пауза"}
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-6">
        {phone ? (
          <details className="rounded-xl border border-neutral-border bg-white px-4 py-3">
            <summary className="flex min-h-10 cursor-pointer items-center text-sm font-bold text-neutral-text">
              Почему числа не совпадают с кабинетом
            </summary>
            <div className="mt-2">{disclaimer}</div>
          </details>
        ) : (
          disclaimer
        )}

        <StatusBar
          live={live}
          paused={paused}
          down={down}
          age={age}
          lag={lag}
          report={report}
          firstLoad={firstLoad}
        />

        {error ? (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700">
            {error}
          </div>
        ) : null}

        {phone ? (
          // На телефоне два отбора уезжают в шторку: две строки с подписями и
          // селектами рвались на 320px. Что отобрано, видно чипами под кнопкой.
          <div className="flex flex-col gap-2">
            <FiltersButton
              count={filtersCount}
              onClick={() => setFiltersOpen(true)}
              className="w-full justify-center"
            />
            {filtersCount > 0 ? (
              <div className="flex flex-wrap gap-2">
                {entityType ? (
                  <FilterChip
                    label={`Тип: ${entityLabel(entityType)}`}
                    onClear={() => setEntityType("")}
                  />
                ) : null}
                {action ? (
                  <FilterChip
                    label={`Действие: ${actionLabel(action)}`}
                    onClear={() => setAction("")}
                  />
                ) : null}
              </div>
            ) : null}
            <FiltersSheet
              open={filtersOpen}
              onClose={() => setFiltersOpen(false)}
              count={filtersCount}
              onReset={resetFilters}
            >
              <FilterField label="Тип объекта">
                <select
                  value={entityType}
                  onChange={(e) => setEntityType(e.target.value)}
                  className={SHEET_SELECT}
                >
                  <option value="">Все</option>
                  {ENTITY_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </FilterField>
              <FilterField label="Действие">
                <select
                  value={action}
                  onChange={(e) => setAction(e.target.value)}
                  className={SHEET_SELECT}
                >
                  <option value="">Все</option>
                  {ACTION_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </FilterField>
            </FiltersSheet>
          </div>
        ) : (
          <Filters
            entityType={entityType}
            action={action}
            onEntityType={setEntityType}
            onAction={setAction}
          />
        )}

        <section className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-3">
          <Metric
            icon="analytics"
            label="Событий за окно"
            value={report ? num(report.events) : null}
            hint={`Окно ${formatSeconds(report?.window_seconds ?? windowSeconds) ?? DASH}, сырьё без фильтров агрегата`}
          />
          <Metric
            icon="monitoring"
            label="Событий в секунду"
            value={perSecond === null ? null : perSecond.toFixed(2).replace(".", ",")}
            hint="Среднее за окно, а не мгновенная скорость"
          />
          <Metric
            icon="mobile"
            label="Устройств"
            value={report ? num(report.devices) : null}
            hint="Разных device_id за окно, не охват из кабинета"
          />
          <Metric
            icon="person"
            label="Авторизованных"
            value={report ? num(report.users) : null}
            hint="Разных user_id; события гостей сюда не входят"
          />
          <Metric
            icon="shield"
            label="Не зачтено"
            value={report ? num(report.not_counted) : null}
            hint="Вердикт антинакрутки: событие доехало, в агрегат не пойдёт"
            tone="warn"
          />
          <Metric
            icon="construction"
            label="Нагрузочных"
            value={report ? num(report.test_events) : null}
            hint="Помечены is_load_test; в дневные агрегаты не попадают"
            tone="warn"
          />
        </section>

        <Sparkline
          seconds={report?.seconds ?? []}
          now={report?.now ?? null}
          depth={phone ? SPARK_DEPTH_PHONE : SPARK_DEPTH}
        />

        {firstLoad ? (
          <Empty
            icon="progress_activity"
            title="Читаем поток"
            text="Первый ответ приходит за доли секунды. Если экран остался пустым, смотрите строку состояния выше."
          />
        ) : (
          <>
            <GroupsByEntity groups={report?.groups ?? []} now={report?.now ?? null} />

            <div className="grid gap-4 lg:grid-cols-2">
              <Dimension
                title="Источники"
                rows={report?.sources ?? []}
                hint="Сквозная точка входа события: по ней в кабинете строятся воронки."
              />
              <Dimension
                title="Платформы"
                rows={report?.platforms ?? []}
                hint="Из attributes.platform — что прислал сам клиент, а не что определил сервер."
              />
            </div>

            <TopEntities rows={report?.top_entities ?? []} />

            <Feed events={feed} now={report?.now ?? null} paused={paused} />
          </>
        )}
      </div>
    </AdminPage>
  );
}

/**
 * Строка состояния: идёт ли поток, какова задержка конвейера, читается ли
 * ручка вообще.
 *
 * Три разных ответа, и ни один не выводится из остальных: поток может молчать
 * при живой ручке (никто ничего не нажимает), ручка может отвечать ошибкой при
 * свежих числах на экране (они от прошлого ответа), а пауза — это решение
 * человека, а не состояние системы.
 */
function StatusBar({
  live,
  paused,
  down,
  age,
  lag,
  report,
  firstLoad,
}: {
  live: boolean;
  paused: boolean;
  down: boolean;
  age: number | null;
  lag: number | null;
  report: LiveReport | null;
  firstLoad: boolean;
}) {
  const tone = down
    ? "border-rose-200 bg-rose-50 text-rose-700"
    : paused
      ? "border-neutral-border bg-gray-50 text-neutral-text-secondary"
      : live
        ? "border-emerald-200 bg-emerald-50 text-emerald-700"
        : "border-amber-200 bg-amber-50 text-amber-700";

  const state = down
    ? "Аналитика не отвечает"
    : paused
      ? "Опрос на паузе"
      : firstLoad
        ? "Первый запрос"
        : live
          ? "Поток идёт"
          : "Событий нет";

  return (
    <div className={`flex flex-wrap items-center gap-x-5 gap-y-2 rounded-xl border px-4 py-3 ${tone}`}>
      <span className="flex items-center gap-2 text-sm font-bold">
        <span
          className={`inline-block size-2 rounded-full ${
            down ? "bg-rose-500" : paused ? "bg-gray-400" : live ? "animate-pulse bg-emerald-500" : "bg-amber-500"
          }`}
          aria-hidden
        />
        {state}
      </span>

      <span className="text-sm">
        Последнее событие:{" "}
        <span className="font-bold tabular-nums">
          {age === null ? DASH : age < 2 ? "только что" : `${formatSeconds(age)} назад`}
        </span>
        {report?.last_occurred_at ? (
          <span className="ml-1 text-xs opacity-80">
            ({formatMoscowTime(report.last_occurred_at)} МСК)
          </span>
        ) : null}
      </span>

      <span className="text-sm">
        Задержка записи:{" "}
        <span className="font-bold tabular-nums">{formatSeconds(lag) ?? DASH}</span>{" "}
        <span className="text-xs opacity-80">от нажатия до строки в таблице</span>
      </span>

      {down ? (
        <span className="text-xs">
          Числа на экране — от последнего удавшегося ответа. Опрос продолжается, экран
          восстановится сам.
        </span>
      ) : null}
    </div>
  );
}

/** Селект внутри шторки фильтров: во всю ширину и ростом с главную кнопку. */
const SHEET_SELECT =
  "h-11 w-full rounded-lg border border-neutral-border bg-white px-3 text-sm font-medium text-neutral-text shadow-sm";

/** Чип активного отбора под кнопкой «Фильтры»: снимается крестиком, не открывая шторку. */
function FilterChip({ label, onClear }: { label: string; onClear: () => void }) {
  return (
    <button
      type="button"
      onClick={onClear}
      className="inline-flex h-9 max-w-full items-center gap-1 rounded-full border border-primary bg-primary/[0.06] pl-3 pr-2 text-[13px] font-bold text-primary"
    >
      <span className="truncate">{label}</span>
      <Icon name="close" className="shrink-0 text-base" />
    </button>
  );
}

/**
 * Фильтры по типу объекта и действию.
 *
 * Обычные `select`, а не сегменты: типов девять, действий пятнадцать, и в жёлоб
 * сегментов они не помещаются ни на каком экране. Фильтр здесь про удобство
 * чтения, а не про права — ручка админская, и поток она отдаёт целиком.
 */
function Filters({
  entityType,
  action,
  onEntityType,
  onAction,
}: {
  entityType: string;
  action: string;
  onEntityType: (value: string) => void;
  onAction: (value: string) => void;
}) {
  const select =
    "h-10 rounded-lg border border-neutral-border bg-white px-3 text-sm font-medium text-neutral-text shadow-sm";

  return (
    <div className="flex flex-wrap items-center gap-3">
      <label className="flex items-center gap-2 text-sm text-neutral-text-secondary">
        Тип объекта
        <select
          value={entityType}
          onChange={(e) => onEntityType(e.target.value)}
          className={select}
        >
          <option value="">Все</option>
          {ENTITY_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </label>

      <label className="flex items-center gap-2 text-sm text-neutral-text-secondary">
        Действие
        <select value={action} onChange={(e) => onAction(e.target.value)} className={select}>
          <option value="">Все</option>
          {ACTION_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </label>

      {entityType || action ? (
        <button
          type="button"
          onClick={() => {
            onEntityType("");
            onAction("");
          }}
          className="inline-flex h-10 items-center gap-1.5 rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50"
        >
          <Icon name="close" className="text-lg" />
          Сбросить
        </button>
      ) : null}
    </div>
  );
}
