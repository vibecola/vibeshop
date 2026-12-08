"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { TimelineChart } from "@/components/analytics/TimelineChart";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import { DASH, dayLabel, num } from "@/lib/format";
import {
  byMonth,
  fetchStoreInstalls,
  isServiceDown,
  PLATFORM_LABEL,
  totalForDay,
  type StoreDay,
  type StoreInstallsReport,
  type StoreSource,
} from "@/lib/store-installs";

import { Metric, Notice } from "./InstallsClient";

/**
 * Вкладка «По магазинам» экрана /admin/app-installs.
 *
 * Отвечает на вопрос, которого соседняя вкладка не закрывает и закрыть не
 * может: **сколько установок было всего**. Там наш счётчик — установки,
 * связанные с компанией через `ref` в партнёрской ссылке; здесь счётчик самих
 * магазинов, который видит и органику, но про компанию не знает ничего.
 *
 * Поэтому числа двух вкладок НЕ сходятся и сходиться не должны, и складывать их
 * нельзя: это два счётчика одних и тех же установок. Экран говорит это словами
 * в блоке «Как читать эти числа», а не оставляет человеку догадываться по
 * расхождению.
 *
 * График по дням здесь есть — в отличие от вкладки компаний, где его нет
 * намеренно. Разница не в аккуратности, а в данных: у постбэка дневного
 * агрегата не существует, а магазины отдают ровно суточные числа.
 */

const PLATFORMS = [
  { value: "all", label: "Обе" },
  { value: "ios", label: "iOS" },
  { value: "android", label: "Android" },
] as const;

const GRAINS = [
  { value: "day", label: "По дням" },
  { value: "month", label: "По месяцам" },
] as const;

type Platform = (typeof PLATFORMS)[number]["value"];
type Grain = (typeof GRAINS)[number]["value"];

type Props = {
  /** Границы периода, общие с соседней вкладкой: `YYYY-MM-DD`. */
  from: string;
  to: string;
  /** «Всё время»: начало не передаётся, сервер берёт первые собранные сутки. */
  allTime: boolean;
  invalidRange: boolean;
};

export function StoreInstallsTab({ from, to, allTime, invalidRange }: Props) {
  const [report, setReport] = useState<StoreInstallsReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [down, setDown] = useState(false);
  const [error, setError] = useState("");
  const [platform, setPlatform] = useState<Platform>("all");
  const [grain, setGrain] = useState<Grain>("day");

  // Гонка ответов: период переключают быстрее сети, и ответ на прошлый запрос,
  // придя вторым, перезаписал бы текущий.
  const requestId = useRef(0);

  const load = useCallback(async () => {
    if (invalidRange) return;
    const id = (requestId.current += 1);
    setLoading(true);
    setError("");
    try {
      const data = await fetchStoreInstalls({ dateFrom: allTime ? undefined : from, dateTo: to });
      if (id !== requestId.current) return;
      setReport(data);
      setDown(false);
    } catch (err) {
      if (id !== requestId.current) return;
      if (isServiceDown(err)) {
        setDown(true);
      } else {
        setError((err as Error).message || "Не удалось загрузить отчёт магазинов.");
      }
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [allTime, from, invalidRange, to]);

  useEffect(() => {
    void load();
  }, [load]);

  if (invalidRange) {
    return (
      <Notice
        icon="event_busy"
        title="Начало периода позже конца"
        text="Поменяйте даты местами — отчёт считается по включительным границам суток."
      />
    );
  }

  if (down) {
    return (
      <Notice
        icon="cloud_off"
        title="Отчёт магазинов недоступен"
        text="Сервер не отдал собранные числа. Сами данные при этом не теряются: их складывает в базу отдельная тянучка, раз в час."
      />
    );
  }

  const days = report?.days ?? [];
  const totals = report?.totals;

  // Ряд для графика. Пропуск остаётся пропуском: ноль на месте суток, за
  // которые файл не приехал, нарисовал бы провал установок на ровном месте.
  const series =
    grain === "month"
      ? byMonth(days).map((m) => ({ label: m.label, value: m.value }))
      : days.map((day) => ({
          label: dayLabel(day.day),
          value: pickValue(day, platform),
        }));

  // Карточки по платформам, без общей суммы. Сумма складывала первые загрузки
  // iOS с повторными и стояла рядом с одними первыми — 133 против 116 читалось
  // как «17 установок Android», которого на экране ещё не было. Да и меры у
  // платформ разные: у Apple загрузки на Apple ID, у Google установки на
  // устройство, а удаления iOS занижены выборкой — складывать их не с чем.
  const iosInstalls = totals?.ios.installs ?? null;

  return (
    <div className="flex flex-col gap-6">
      <p className="text-xs leading-relaxed text-neutral-text-secondary">
        Считают сами магазины: App Store и Google Play. Здесь все установки, включая органику, но
        без разбивки по компаниям: магазин знает рекламную кампанию, а не нашу компанию. С числами
        соседней вкладки эти не складываются — там тот же поток установок, посчитанный по-другому.
      </p>

      {report ? (
        <div className="flex flex-col gap-3">
          <SourceNotice
            source={report.sources.app_store}
            title="App Store"
            waiting="Apple готовит первые отчёты сутки-двое после подписки. Данные появятся сами."
          />
          <SourceNotice
            source={{ ...report.sources.app_store.history, coverage: null }}
            title="App Store, история"
            waiting="Apple ещё собирает историю до 13 сентября — разовую выгрузку он готовит несколько суток. Сейчас здесь только свежие дни; прошлые появятся сами."
          />
          {report.sources.app_store.deletions ? (
            <SourceNotice
              source={{ ...report.sources.app_store.deletions, coverage: null }}
              title="App Store, удаления"
              waiting="Apple ещё готовит отчёт об удалениях. Установки это не задерживает."
            />
          ) : null}
          <SourceNotice
            source={report.sources.google_play}
            title="Google Play"
            waiting="Отчёт за начавшийся месяц Play выкладывает не с первого числа."
          />
        </div>
      ) : null}

      {error ? (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700">
          {error}
        </div>
      ) : null}

      <section className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
        <Metric
          icon="mobile"
          label="iOS, первые загрузки"
          value={loading && !report ? null : num(totals?.ios.first_downloads ?? null)}
          hint={
            iosInstalls !== null
              ? `Как «Первые загрузки» в App Store Connect. С повторными и восстановлениями — ${num(iosInstalls)}`
              : "Прочерк — отчёты Apple за этот период ещё не приехали"
          }
        />
        <Metric
          icon="android"
          label="Android, установки"
          value={loading && !report ? null : num(totals?.android.installs ?? null)}
          hint="Установки на устройства, как в Play Console. Прочерк — бакет отчётов Google не подключён или пуст"
        />
        <Metric
          icon="delete"
          label="iOS, удаления"
          value={loading && !report ? null : num(totals?.ios.deletions ?? null)}
          hint="Только устройства, где разрешили делиться аналитикой с разработчиками, поэтому число занижено"
        />
        <Metric
          icon="delete"
          label="Android, удаления"
          value={loading && !report ? null : num(totals?.android.deletions ?? null)}
          hint="Удаления с устройств, как в Play Console"
        />
      </section>

      <section className="flex flex-col gap-3 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-base font-bold text-neutral-text">Установки по времени</h2>
          <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
            {grain === "day" ? (
              <SegmentedControl
                options={PLATFORMS}
                value={platform}
                onChange={setPlatform}
                ariaLabel="Платформа"
                stretch
              />
            ) : null}
            <SegmentedControl
              options={GRAINS}
              value={grain}
              onChange={setGrain}
              ariaLabel="Шаг графика"
              stretch
            />
          </div>
        </div>
        {series.some((point) => point.value !== null) ? (
          <div className="h-[260px]">
            <TimelineChart
              labels={series.map((point) => point.label)}
              values={series.map((point) => point.value)}
              title="Установок"
            />
          </div>
        ) : (
          <p className="py-10 text-center text-sm text-neutral-text-secondary">
            За этот период данных магазинов пока нет.
          </p>
        )}
        <p className="text-xs leading-relaxed text-neutral-text-secondary">
          Разрыв линии — не ноль, а сутки, за которые отчёт ещё не приехал. Оба магазина считают
          день закрытым через сутки-двое, поэтому последние дни периода дозаполняются задним
          числом.
        </p>
      </section>

      <DaysTable days={days} loading={loading && !report} />

      <HowToReadStores />
    </div>
  );
}

/** Значение для графика с учётом выбранной платформы. */
function pickValue(day: StoreDay, platform: Platform): number | null {
  if (platform === "ios") return day.ios?.installs ?? null;
  if (platform === "android") return day.android?.installs ?? null;
  return totalForDay(day);
}

/** Сумма тех чисел, что есть; `null`, если нет ни одного. */
function sumOrNull(values: (number | null | undefined)[]): number | null {
  const present = values.filter((value): value is number => typeof value === "number");
  return present.length ? present.reduce((sum, value) => sum + value, 0) : null;
}

/**
 * Состояние источника словами.
 *
 * Пустой график и «источник не настроен» выглядят одинаково, поэтому строка
 * появляется всегда, кроме `ok`: молчание в этом месте читается как «данные
 * полные», а это самое дорогое из возможных недоразумений.
 */
function SourceNotice({
  source,
  title,
  waiting,
}: {
  source: StoreSource;
  title: string;
  waiting: string;
}) {
  if (source.state === "ok") return null;

  const tone =
    source.state === "error"
      ? "border-rose-200 bg-rose-50 text-rose-800"
      : "border-amber-200 bg-amber-50 text-amber-900";
  const text =
    source.state === "not_configured"
      ? "Источник не подключён: нет ключа или адреса отчётов."
      : source.state === "error"
        ? source.error || "Последний заход за отчётами не удался."
        : waiting;

  return (
    <div className={`flex items-start gap-2 rounded-xl border px-4 py-3 text-sm ${tone}`}>
      <Icon name="info" className="mt-0.5 text-lg" />
      <span>
        <span className="font-bold">{title}: </span>
        {text}
        {source.coverage ? (
          <span className="opacity-80">
            {" "}
            Уже собрано: {source.coverage.first_day} — {source.coverage.last_day}.
          </span>
        ) : null}
      </span>
    </div>
  );
}

/**
 * Таблица по суткам.
 *
 * Показывает только те сутки, за которые хоть что-то есть: строки-пустышки за
 * недоехавшие дни заполнили бы таблицу прочерками и спрятали настоящие числа.
 * Сам факт неполноты объясняет строка под графиком и плашки источников.
 */
function DaysTable({ days, loading }: { days: StoreDay[]; loading: boolean }) {
  const phone = usePhone();
  const rows = days.filter((day) => day.ios || day.android);

  if (loading) {
    return (
      <div className="flex animate-pulse flex-col gap-3 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
        {[0, 1, 2, 3, 4].map((i) => (
          <div key={i} className="flex items-center gap-4">
            <div className="h-4 w-32 rounded bg-slate-200" />
            <div className="h-4 w-16 rounded bg-slate-200" />
            <div className="h-4 w-16 rounded bg-slate-200" />
          </div>
        ))}
      </div>
    );
  }

  if (!rows.length) {
    return (
      <Notice
        icon="calendar_month"
        title="Суток с данными пока нет"
        text="Как только магазины отдадут первые отчёты, дни появятся здесь сами: тянучка ходит за ними раз в час."
      />
    );
  }

  if (phone) {
    // Сутки — строкой в две линии: пять колонок в 320px читались бы только
    // через горизонтальную прокрутку, где дата уезжает из виду первой.
    return (
      <section className="flex flex-col gap-3">
        <h2 className="text-base font-bold text-neutral-text">По суткам</h2>
        <ul className="divide-y divide-neutral-border rounded-xl border border-neutral-border bg-white shadow-sm">
          {[...rows].reverse().map((day) => (
            <li key={day.day} className="px-4 py-2.5">
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-sm font-medium text-neutral-text">{day.day}</span>
                <span className="text-sm tabular-nums text-neutral-text">
                  iOS {num(day.ios?.installs ?? null)} · Android{" "}
                  {num(day.android?.installs ?? null)}
                </span>
              </div>
              <div className="mt-0.5 text-xs tabular-nums text-neutral-text-secondary">
                удалений {num(sumOrNull([day.ios?.deletions, day.android?.deletions]))} ·
                устройств (Android){" "}
                {day.android?.devices === null || day.android?.devices === undefined
                  ? DASH
                  : num(day.android.devices)}
              </div>
            </li>
          ))}
        </ul>
      </section>
    );
  }

  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-base font-bold text-neutral-text">По суткам</h2>
      <div className="overflow-x-auto rounded-xl border border-neutral-border bg-white shadow-sm">
        <table className="w-full min-w-[640px] text-left text-sm">
          <thead className="border-b border-neutral-border bg-gray-50 text-xs uppercase tracking-wide text-neutral-text-secondary">
            <tr>
              <th className="px-4 py-3 font-semibold">Дата</th>
              <th className="px-4 py-3 text-right font-semibold">iOS</th>
              <th className="px-4 py-3 text-right font-semibold">Android</th>
              <th className="px-4 py-3 text-right font-semibold">Удалений</th>
              <th className="px-4 py-3 text-right font-semibold">Устройств</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-neutral-border">
            {[...rows].reverse().map((day) => (
              <tr key={day.day} className="hover:bg-gray-50/60">
                <td className="whitespace-nowrap px-4 py-3 font-medium text-neutral-text">
                  {day.day}
                </td>
                <td className="px-4 py-3 text-right text-neutral-text">
                  {num(day.ios?.installs ?? null)}
                </td>
                <td className="px-4 py-3 text-right text-neutral-text">
                  {num(day.android?.installs ?? null)}
                </td>
                <td className="px-4 py-3 text-right text-neutral-text-secondary">
                  {num(sumOrNull([day.ios?.deletions, day.android?.deletions]))}
                </td>
                <td
                  className="px-4 py-3 text-right text-neutral-text-secondary"
                  title="Активные устройства: только Android, у Apple такой колонки в отчёте нет"
                >
                  {day.android?.devices === null || day.android?.devices === undefined
                    ? DASH
                    : num(day.android.devices)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/**
 * «Как читать эти числа» — свёрнутый блок, как на соседней вкладке.
 *
 * Держит ровно те три вещи, из-за которых человек решил бы, что где-то ошибка:
 * расхождение с нашим счётчиком, отставание суток и отсутствие компаний.
 */
function HowToReadStores() {
  return (
    <details className="rounded-xl border border-neutral-border bg-white px-4 py-3 text-sm">
      <summary className="cursor-pointer list-none font-semibold text-neutral-text">
        <span className="inline-flex items-center gap-2">
          <Icon name="help" className="text-lg text-primary" />
          Как читать эти числа
        </span>
      </summary>
      <div className="mt-3 flex flex-col gap-3 text-xs leading-relaxed text-neutral-text-secondary">
        <p>
          <span className="font-semibold text-neutral-text">
            Обновления приложения установками не считаются.
          </span>{" "}
          В отчёте Apple обновление записано тем же событием, что и установка; здесь оно
          отброшено. «Установок» — это первые загрузки и повторные (удалил и поставил снова,
          поставил на второе устройство). Карточка iOS показывает только первые загрузки — то же
          число, что App Store Connect. Сверять с ним нужно за одинаковый период.
        </p>
        <p>
          <span className="font-semibold text-neutral-text">
            Здесь установок больше, чем на вкладке компаний, и так и должно быть.
          </span>{" "}
          Там считается только то, что пришло по партнёрским ссылкам и что трекер сумел приписать
          компании. Здесь — все установки, включая тех, кто нашёл приложение в магазине сам.
          Складывать два числа нельзя: это один и тот же поток установок, посчитанный дважды.
        </p>
        <p>
          <span className="font-semibold text-neutral-text">Компаний в этой вкладке нет.</span> В
          магазин доезжает рекламная кампания из ссылки, а наш {PLATFORM_LABEL.ios}- и
          Android-идентификатор компании до него не доходит вовсе. Разрез по компаниям живёт на
          соседней вкладке и другого источника иметь не может.
        </p>
        <p>
          <span className="font-semibold text-neutral-text">Последние дни дозаполняются.</span> Оба
          магазина отдают файлы раз в сутки и считают день закрытым через сутки-двое. Вчерашнее
          число может подрасти, а разрыв на графике означает «файла ещё нет», а не «установок не
          было».
        </p>
        <p>
          <span className="font-semibold text-neutral-text">
            Установка и загрузка — разные вещи.
          </span>{" "}
          Здесь считаются установки на устройства: так у обеих платформ колонка значит одно и то
          же. Загрузок в магазинах всегда больше — туда попадают повторные скачивания и установка
          на второе устройство.
        </p>
      </div>
    </details>
  );
}
