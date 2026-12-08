"use client";

import { BarList } from "@/components/analytics/BarList";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon, type IconName } from "@/components/icons";
import {
  ACCOUNT_PLATFORM_LABELS,
  avgConcurrent,
  avgLabel,
  change,
  changeLabel,
  cityLabel,
  durationLabel,
  labelOf,
  minutesLabel,
  PROVIDER_LABELS,
  SESSION_BUCKET_LABELS,
  type AccountsBucket,
  type AccountsReport,
  type PeriodSummary,
  type SessionBucket,
  moscowDay,
  moscowHour,
  MSK_DATE_TIME,
  platformLabel,
  versionLabel,
  type DimensionRow,
  type OnlineHour,
  type OnlineMinute,
  type PeriodRow,
} from "@/lib/app-audience";
import { DASH, num } from "@/lib/format";

/**
 * Блоки экрана аудитории: плитки, искра, тепловая карта, таблицы разрезов.
 *
 * Общее правило на весь файл: `null` рисуется прочерком, ноль — нулём. Час без
 * строки в агрегате значит «проход до него не дошёл», час со строкой и нулём —
 * «никого не было», и путать их нельзя нигде.
 */

/* ─── Плитки ───────────────────────────────────────────────────────────── */

export function Tile({
  label,
  value,
  hint,
  icon,
}: {
  label: string;
  value: React.ReactNode;
  hint?: React.ReactNode;
  icon?: IconName;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1 rounded-xl border border-neutral-border bg-white p-3 shadow-sm sm:p-5">
      <div className="flex items-center gap-2 text-xs leading-tight text-neutral-text-secondary sm:text-sm">
        {icon ? <Icon name={icon} className="shrink-0 text-base" /> : null}
        <span>{label}</span>
      </div>
      <div className="truncate text-2xl font-bold tabular-nums text-neutral-text">{value}</div>
      {hint ? <div className="text-xs text-neutral-text-secondary">{hint}</div> : null}
    </div>
  );
}

/* ─── Искра за час ─────────────────────────────────────────────────────── */

/**
 * Поминутная искра последнего часа.
 *
 * Отвечает не «сколько людей», а «идёт ли поток прямо сейчас»: по ней видно,
 * что события перестали доезжать, даже когда число за окно ещё ненулевое.
 * Минуты без событий сервер не присылает — пустые деления достраиваются здесь,
 * иначе провал в потоке выглядел бы как плотный ряд.
 */
export function MinuteSpark({ minutes }: { minutes: OnlineMinute[] }) {
  const now = Date.now();
  const buckets = new Array(60).fill(0) as number[];

  for (const m of minutes) {
    const ago = Math.floor((now - new Date(m.minute).getTime()) / 60000);
    const index = 59 - ago;
    if (index >= 0 && index < 60) buckets[index] = m.devices;
  }

  const max = Math.max(1, ...buckets);
  const last = buckets[buckets.length - 1];

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex h-16 items-end gap-[2px]" aria-hidden>
        {buckets.map((value, index) => (
          <div
            key={index}
            className="flex-1 rounded-sm bg-primary/70"
            style={{ height: `${Math.max(2, (value / max) * 100)}%`, opacity: value ? 1 : 0.15 }}
            title={`${value} устройств`}
          />
        ))}
      </div>
      {/* Числа текстом, а не только в `title`: на тач-экране подсказку столбика
          не открыть, а «идёт ли поток сейчас» — это последняя минута. */}
      <p className="text-xs tabular-nums text-neutral-text-secondary">
        Последняя минута: {num(last)} устройств, пик часа {num(max)}
      </p>
    </div>
  );
}

/* ─── Разрезы ──────────────────────────────────────────────────────────── */

export function DimensionTable({
  title,
  rows,
  kind,
  empty,
}: {
  title: string;
  rows: DimensionRow[];
  kind: "platform" | "city" | "app_version";
  empty: string;
}) {
  const phone = usePhone();
  return (
    <div className="flex flex-col rounded-xl border border-neutral-border bg-white shadow-sm">
      <div className="border-b border-neutral-border px-4 py-3 text-sm font-semibold text-neutral-text">
        {title}
      </div>
      {rows.length === 0 ? (
        <div className="px-4 py-6 text-sm text-neutral-text-secondary">{empty}</div>
      ) : phone ? (
        // Строка в две линии: третья колонка таблицы на 320px уходила за край.
        <ul className="flex flex-col">
          {rows.map((row) => (
            <li key={row.value} className="border-t border-neutral-border px-4 py-2">
              <div className="flex items-baseline justify-between gap-3">
                <span className="min-w-0 truncate text-sm text-neutral-text">
                  {dimensionLabel(kind, row)}
                </span>
                <span className="shrink-0 text-sm font-bold tabular-nums text-neutral-text">
                  {num(row.devices)}
                </span>
              </div>
              <div className="text-xs tabular-nums text-neutral-text-secondary">
                устройств · событий {num(row.events)}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-neutral-text-secondary">
              <th className="px-4 py-2 font-medium">Значение</th>
              <th className="px-4 py-2 text-right font-medium">Устройств</th>
              <th className="px-4 py-2 text-right font-medium">Событий</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.value} className="border-t border-neutral-border">
                <td className="px-4 py-2 text-neutral-text">{dimensionLabel(kind, row)}</td>
                <td className="px-4 py-2 text-right tabular-nums">{num(row.devices)}</td>
                <td className="px-4 py-2 text-right tabular-nums text-neutral-text-secondary">
                  {num(row.events)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function dimensionLabel(kind: "platform" | "city" | "app_version", row: DimensionRow): string {
  if (kind === "platform") return platformLabel(row.value);
  if (kind === "city") return cityLabel(row);
  return versionLabel(row.value);
}

/**
 * Разрез за период: уникальные устройства за весь период, пик за сутки и число событий.
 */
export function PeriodBreakdown({
  title,
  rows,
  kind,
  empty,
}: {
  title: string;
  rows: PeriodRow[];
  kind: "platform" | "city" | "app_version";
  empty: string;
}) {
  const phone = usePhone();
  return (
    <div className="flex flex-col overflow-x-auto rounded-xl border border-neutral-border bg-white shadow-sm">
      <div className="border-b border-neutral-border px-4 py-3 text-sm font-semibold text-neutral-text">
        {title}
      </div>
      {rows.length === 0 ? (
        <div className="px-4 py-6 text-sm text-neutral-text-secondary">{empty}</div>
      ) : phone ? (
        // Четыре колонки с длинными подписями на телефоне — карточка-строка:
        // крупно уникальные устройства за период, остальное подстрочником.
        <ul className="flex flex-col">
          {rows.map((row) => (
            <li key={`${row.dimension}:${row.value}`} className="border-t border-neutral-border px-4 py-2">
              <div className="flex items-baseline justify-between gap-3">
                <span className="min-w-0 truncate text-sm text-neutral-text">
                  {dimensionLabel(kind, row as unknown as DimensionRow)}
                </span>
                <span className="shrink-0 text-sm font-bold tabular-nums text-neutral-text">
                  {row.devices != null ? num(row.devices) : DASH}
                </span>
              </div>
              <div className="text-xs tabular-nums text-neutral-text-secondary">
                устройств за период · максимум в сутки {num(row.devices_per_day_max)} ·
                событий {num(row.events)}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <table className="w-full min-w-[520px] text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-neutral-text-secondary">
              <th className="px-4 py-2 font-medium">Значение</th>
              <th className="px-4 py-2 text-right font-medium">Устройств за период</th>
              <th className="px-4 py-2 text-right font-medium">Максимум в сутки</th>
              <th className="px-4 py-2 text-right font-medium">Событий за период</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={`${row.dimension}:${row.value}`} className="border-t border-neutral-border">
                <td className="px-4 py-2 text-neutral-text">
                  {dimensionLabel(kind, row as unknown as DimensionRow)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums font-medium">
                  {row.devices != null ? num(row.devices) : DASH}
                </td>
                <td className="px-4 py-2 text-right tabular-nums">{num(row.devices_per_day_max)}</td>
                <td className="px-4 py-2 text-right tabular-nums text-neutral-text-secondary">
                  {num(row.events)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

/* ─── Тепловая карта день × час ────────────────────────────────────────── */

export type HeatMetric = "devices" | "peak" | "avg";

/**
 * Таблица «день × час»: в клетке либо охват за час, либо пик одновременных.
 *
 * Часы, которых нет в ответе, — это не нули: агрегат до них не дошёл или
 * событий не было вовсе, и различить эти случаи здесь нечем. Поэтому клетка
 * без строки рисуется пустой, а не нулевой, и в подписи под таблицей сказано,
 * что означает пустота.
 */
export function HeatMap({
  hours,
  metric,
  days,
}: {
  hours: OnlineHour[];
  metric: HeatMetric;
  days: string[];
}) {
  const byDay = new Map<string, Map<number, OnlineHour>>();
  for (const hour of hours) {
    const day = moscowDay(hour.hour);
    if (!byDay.has(day)) byDay.set(day, new Map());
    byDay.get(day)!.set(moscowHour(hour.hour), hour);
  }

  // Средний онлайн часа — активные минуты на шестьдесят; у часов до миграции
  // 028 минут нет, и клетка остаётся пустой, а не нулевой.
  const cellValue = (hour: OnlineHour | undefined): number | null => {
    if (!hour) return null;
    if (metric === "devices") return hour.devices;
    if (metric === "peak") return hour.peak_concurrent;
    const avg = avgConcurrent(hour.active_minutes, 60);
    return avg === null ? null : Math.round(avg * 10) / 10;
  };

  let max = 1;
  for (const hour of hours) {
    const v = cellValue(hour);
    if (v !== null && v > max) max = v;
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-neutral-border bg-white p-4 shadow-sm">
      {/* На телефоне карта прокручивается вбок с прилипшей колонкой дней; без
          подсказки 24 колонки за краем ничем себя не выдают. */}
      <p className="mb-2 flex items-center gap-1 text-xs text-neutral-text-secondary md:hidden">
        Прокрутите вбок: в строке все 24 часа
        <Icon name="arrow_forward" className="text-base" />
      </p>
      <table className="w-full min-w-[860px] border-separate border-spacing-[2px] text-xs">
        <thead>
          <tr>
            <th className="sticky left-0 z-10 w-24 bg-white text-left font-medium text-neutral-text-secondary">
              День
            </th>
            {Array.from({ length: 24 }, (_, h) => (
              <th key={h} className="text-center font-normal text-neutral-text-secondary">
                {h}
              </th>
            ))}
            <th className="w-16 text-right font-medium text-neutral-text-secondary">За сутки</th>
          </tr>
        </thead>
        <tbody>
          {days.map((day) => {
            const row = byDay.get(day);
            const dayTotal = row
              ? Array.from(row.values()).reduce((acc, h) => acc + h.devices, 0)
              : 0;
            return (
              <tr key={day}>
                <td className="sticky left-0 z-10 whitespace-nowrap bg-white pr-2 text-neutral-text-secondary">
                  {dayShort(day)}
                </td>
                {Array.from({ length: 24 }, (_, h) => {
                  const hour = row?.get(h);
                  const value = cellValue(hour);
                  return (
                    <td key={h} className="p-0">
                      <div
                        className="h-6 rounded-sm text-center leading-6 text-[11px] text-neutral-text"
                        style={{
                          backgroundColor:
                            value === null
                              ? "transparent"
                              : `rgba(19, 127, 236, ${Math.max(0.08, value / max)})`,
                          border: value === null ? "1px dashed #e5e7eb" : "none",
                        }}
                        title={
                          value === null
                            ? `${dayShort(day)}, ${h}:00 — не считали`
                            : `${dayShort(day)}, ${h}:00 — ${value}`
                        }
                      >
                        {value ? (metric === "avg" ? avgLabel(value) : value) : ""}
                      </div>
                    </td>
                  );
                })}
                <td className="pl-2 text-right tabular-nums text-neutral-text-secondary">
                  {row ? num(dayTotal) : DASH}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-3 text-xs text-neutral-text-secondary">
        Пустая клетка значит, что за этот час агрегат не считали. Ноль показывается числом.
        Часы московские, как и границы суток.
      </p>
    </div>
  );
}

function dayShort(day: string): string {
  return new Date(`${day}T12:00:00Z`).toLocaleDateString("ru-RU", {
    day: "numeric",
    month: "short",
    weekday: "short",
    timeZone: "UTC",
  });
}

/* ─── Динамика: период против предыдущего ─────────────────────────────── */

type GrowthRow = {
  key: string;
  label: string;
  current: number | null;
  previous: number | null;
  format: (value: number | null) => string;
  hint?: string;
};

/**
 * «Было — стало» по сводкам двух соседних периодов одинаковой длины.
 *
 * Процент считается от прошлого числа и показывается ВМЕСТЕ с ним: «+900%»
 * без «было 0.5» читался бы как успех, хотя это пять человек вместо
 * половины. Порога по базе нет намеренно — экран существует ради первых
 * маленьких чисел, см. `change` в app-audience-math.
 */
export function GrowthTable({
  current,
  previous,
  days,
}: {
  current: PeriodSummary;
  previous: PeriodSummary;
  days: number;
}) {
  const rows: GrowthRow[] = [
    {
      key: "avg_concurrent",
      label: "Средний онлайн",
      current: current.avgConcurrent,
      previous: previous.avgConcurrent,
      format: avgLabel,
      hint: "человеко-минуты в приложении, делённые на минуты суток",
    },
    {
      key: "avg_devices",
      label: "Устройств в сутки",
      current: current.avgDevices,
      previous: previous.avgDevices,
      format: avgLabel,
      hint: "среднее DAU по дням периода",
    },
    {
      key: "mau",
      label: "За 28 суток",
      current: current.lastMau,
      previous: previous.lastMau,
      format: (v) => (v === null ? DASH : num(v)),
      hint: "разные устройства на конец периода",
    },
    {
      key: "sessions",
      label: "Сессий в сутки",
      current: current.sessionsPerDay,
      previous: previous.sessionsPerDay,
      format: avgLabel,
    },
    {
      key: "avg_session",
      label: "Средняя сессия",
      current: current.avgSessionSeconds,
      previous: previous.avgSessionSeconds,
      format: durationLabel,
    },
    {
      key: "time",
      label: "Время в приложении",
      current: current.totalActiveMinutes,
      previous: previous.totalActiveMinutes,
      format: minutesLabel,
      hint: "сумма активных минут всех устройств за период",
    },
    {
      key: "peak",
      label: "Пик одновременных",
      current: current.peakMax,
      previous: previous.peakMax,
      format: (v) => (v === null ? DASH : num(v)),
    },
  ];

  return (
    <div className="flex flex-col overflow-x-auto rounded-xl border border-neutral-border bg-white shadow-sm">
      <div className="border-b border-neutral-border px-4 py-3">
        <div className="text-sm font-semibold text-neutral-text">Динамика: эти {days} дней против предыдущих {days}</div>
        <div className="text-xs text-neutral-text-secondary">
          Прочерк — за прошлый период число не считали или оно было нулём, и процент от него не берётся.
        </div>
      </div>
      <table className="w-full min-w-[560px] text-sm">
        <thead>
          <tr className="text-left text-xs uppercase tracking-wide text-neutral-text-secondary">
            <th className="px-4 py-2 font-medium">Показатель</th>
            <th className="px-4 py-2 text-right font-medium">Сейчас</th>
            <th className="px-4 py-2 text-right font-medium">Было</th>
            <th className="px-4 py-2 text-right font-medium">Изменение</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const delta = change(row.current, row.previous);
            const tone =
              delta === null ? "text-neutral-text-secondary" : delta >= 0 ? "text-[#1a7f37]" : "text-[#b42318]";
            return (
              <tr key={row.key} className="border-t border-neutral-border">
                <td className="px-4 py-2 text-neutral-text">
                  <div>{row.label}</div>
                  {row.hint ? <div className="text-xs text-neutral-text-secondary">{row.hint}</div> : null}
                </td>
                <td className="px-4 py-2 text-right font-semibold tabular-nums text-neutral-text">
                  {row.format(row.current)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums text-neutral-text-secondary">
                  {row.format(row.previous)}
                </td>
                <td className={`px-4 py-2 text-right tabular-nums font-medium ${tone}`}>{changeLabel(delta)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/* ─── Сессии по длительности ───────────────────────────────────────────── */

export function SessionBuckets({ buckets, empty }: { buckets: SessionBucket[]; empty: string }) {
  const rows = buckets.map((b) => ({
    key: b.bucket,
    label: labelOf(SESSION_BUCKET_LABELS, b.bucket),
    value: b.sessions,
  }));
  return (
    <div className="rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
      <h2 className="mb-1 text-sm font-semibold text-neutral-text">Сессии по длительности, за период</h2>
      <p className="mb-4 text-xs text-neutral-text-secondary">
        Сессия — минуты одного устройства с паузами короче получаса. Одиночный заход без
        дальнейших запросов — «1 минута».
      </p>
      <BarList rows={rows} empty={empty} />
    </div>
  );
}

/* ─── Аккаунты ─────────────────────────────────────────────────────────── */

function bucketRows(rows: AccountsBucket[], labels: Record<string, string>) {
  return rows.map((r) => ({ key: r.value, label: labelOf(labels, r.value), value: r.accounts }));
}

/**
 * Разрезы по аккаунтам: провайдер и платформа последнего входа.
 *
 * Пола и возраста здесь нет намеренно: провайдеры их отдают, но хранить такие
 * данные решено не стоит, и отчёт их не считает.
 */
export function AccountsBreakdowns({ report }: { report: AccountsReport }) {
  const panels: { key: string; title: string; hint: string; rows: ReturnType<typeof bucketRows> }[] = [
    {
      key: "provider",
      title: "Через кого вошли",
      hint: "живые аккаунты по провайдеру входа",
      rows: bucketRows(report.by_provider, PROVIDER_LABELS),
    },
    {
      key: "platform",
      title: "Платформа последнего входа",
      hint: "по самой свежей сессии каждого аккаунта",
      rows: bucketRows(report.by_platform, ACCOUNT_PLATFORM_LABELS),
    },
  ];

  return (
    <div className="grid gap-4 md:grid-cols-2">
      {panels.map((panel) => (
        <div key={panel.key} className="rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
          <h3 className="text-sm font-semibold text-neutral-text">{panel.title}</h3>
          <p className="mb-4 text-xs text-neutral-text-secondary">{panel.hint}</p>
          <BarList rows={panel.rows} empty="Пока пусто" />
        </div>
      ))}
    </div>
  );
}

/* ─── Пояснение ────────────────────────────────────────────────────────── */

/**
 * «Как читать эти числа» — свёрнутый блок под экраном.
 *
 * Он обязателен, а не украшение: число «сейчас в приложении» читается как
 * присутствие, а считается по запросам и событиям, и без этих абзацев экран
 * обещает больше, чем измеряет.
 */
export function HowToRead() {
  return (
    <details className="rounded-xl border border-neutral-border bg-white px-4 py-3 text-sm">
      <summary className="cursor-pointer font-semibold text-neutral-text">
        Как читать эти числа
      </summary>
      <div className="mt-3 flex flex-col gap-3 text-neutral-text-secondary">
        <p>
          <b className="text-neutral-text">Онлайн — это присутствие по запросам.</b> Устройство
          считается в приложении, если за окно прислало событие аналитики или любой запрос к
          серверу: лента, карточка, поиск, профиль. Человек, который листает экран без карточек,
          виден. Не виден только экран, открытый без единого запроса, и через полчаса такой
          тишины сессия считается законченной.
        </p>
        <p>
          <b className="text-neutral-text">Сессия и время в приложении.</b> Сессия — ряд активных
          минут одного устройства с паузами короче 30 минут, как у AppMetrica и Google Analytics.
          Длительность — от первой активной минуты до последней плюс одна: минута засчитывается
          целиком. Средний онлайн — сумма активных минут всех устройств, делённая на минуты
          периода: «в среднем столько человек в приложении в любую минуту».
        </p>
        <p>
          <b className="text-neutral-text">Только приложение.</b> Сайт ни событий аналитики, ни
          заголовка устройства не шлёт, так что веб-посетители здесь не видны ни в одном числе.
        </p>
        <p>
          <b className="text-neutral-text">Устройства и аккаунты — разное.</b> Верхние блоки
          считают устройства по активности; блок «Аккаунты» считает регистрации и входы по базе
          api-server. Устройство без входа — не аккаунт, аккаунт с двумя телефонами — два
          устройства. Пол и возраст из профилей провайдеров не хранятся.
        </p>
        <p>
          <b className="text-neutral-text">С AppMetrica не сойдётся.</b> Там своя идентификация,
          свои сессии и свои правила отсечения. Здесь считаются наши устройства по нашим запросам,
          без нагрузочных прогонов.
        </p>
        <p>
          <b className="text-neutral-text">Прочерк и ноль — разное.</b> Ноль значит «никого не
          было», прочерк — «не считали»: сутки до появления пингов присутствия не несут ни
          минут, ни сессий, а агрегат до этого часа мог не дойти.
        </p>
      </div>
    </details>
  );
}

/* ─── Мелочи ───────────────────────────────────────────────────────────── */

export function UpdatedAt({ value }: { value: string | null }) {
  if (!value) {
    return (
      <span className="text-xs text-neutral-text-secondary">
        За выбранный период агрегат ещё не считали
      </span>
    );
  }
  return (
    <span className="text-xs text-neutral-text-secondary">
      Агрегат пересчитан {MSK_DATE_TIME.format(new Date(value))} МСК
    </span>
  );
}
