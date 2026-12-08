"use client";

import { usePhone } from "@/components/cabinet/usePhone";
import { Icon, type IconName } from "@/components/icons";
import {
  ACTION_LABELS,
  ENTITY_ICONS,
  FALLBACK_ENTITY_ICON,
  actionLabel,
  entityHref,
  entityLabel,
  entityTitle,
  formatMoscowTime,
  type LiveDimension,
  type LiveEvent,
  type LiveGroup,
  type LiveSecond,
  type LiveTopEntity,
} from "@/lib/analytics-live";
import { DASH, num } from "@/lib/format";

/**
 * Куски экрана живого потока. Вынесены из клиента по той же причине, что и в
 * остальных админских разделах: логика опроса и разметка блоков читаются
 * порознь, а вместе — нет.
 *
 * Общее правило всех блоков здесь: **пустое и нулевое различаются**. «Событий
 * за окно не было» и «за окно было 0 таких событий» — на этом экране разные
 * ответы, и первый рисуется словами, а не нулём. Прочерк ставится там, где
 * величины нет вовсе (лаг без единого события), а ноль — там, где её считали.
 */

/** Карточка одного числа сводки. */
export function Metric({
  icon,
  label,
  value,
  hint,
  tone = "normal",
}: {
  icon: IconName;
  label: string;
  value: string | null;
  hint: string;
  /** «warn» — число, ненулевое значение которого требует внимания. */
  tone?: "normal" | "warn";
}) {
  const warn = tone === "warn" && value !== null && value !== "0" && value !== DASH;
  return (
    <div
      className={`flex min-w-0 flex-col gap-1 rounded-xl border px-3 py-3 sm:px-4 ${
        warn ? "border-amber-300 bg-amber-50" : "border-neutral-border bg-white"
      }`}
    >
      <div className="flex items-start gap-1.5 sm:items-center sm:gap-2">
        <Icon
          name={icon}
          className={`shrink-0 text-lg ${warn ? "text-amber-600" : "text-neutral-text-secondary"}`}
        />
        <span className="min-w-0 break-words text-[11px] font-bold uppercase leading-tight tracking-wide text-neutral-text-secondary sm:text-xs">
          {label}
        </span>
      </div>
      <span className="truncate text-2xl font-bold leading-none text-neutral-text tabular-nums">
        {value ?? DASH}
      </span>
      {/* Пояснение на телефоне спрятано: плитки стоят по две в ряд, и три
          строки подписи под каждой отодвигали бы данные на экран вниз. */}
      <span className="hidden text-xs leading-snug text-neutral-text-secondary sm:block">
        {hint}
      </span>
    </div>
  );
}

/**
 * Посекундная гистограмма последних двух минут.
 *
 * Секунды без событий сервер не присылает — их дорисовывает этот компонент,
 * иначе тишина выглядела бы как непрерывный поток из сдвинутых столбиков.
 * Ширина шкалы фиксирована: полоска отвечает на вопрос «идёт ли поток прямо
 * сейчас», и она обязана выглядеть одинаково при любом объёме данных.
 */
export function Sparkline({
  seconds,
  now,
  depth,
}: {
  seconds: LiveSecond[];
  now: string | null;
  depth: number;
}) {
  const end = now ? Math.floor(Date.parse(now) / 1000) : null;
  const bySecond = new Map<number, number>();
  for (const item of seconds) {
    const key = Math.floor(Date.parse(item.second) / 1000);
    if (!Number.isNaN(key)) bySecond.set(key, item.events);
  }

  const bars: { key: number; events: number }[] = [];
  if (end !== null) {
    for (let i = depth - 1; i >= 0; i -= 1) {
      const key = end - i;
      bars.push({ key, events: bySecond.get(key) ?? 0 });
    }
  }
  const peak = Math.max(1, ...bars.map((b) => b.events));
  // Последняя секунда — текстом: на тач-экране `title` столбика не открыть,
  // а «идёт ли поток прямо сейчас» — это ровно её значение.
  const last = bars.length ? bars[bars.length - 1].events : null;

  return (
    <div className="flex flex-col gap-2 rounded-xl border border-neutral-border bg-white px-4 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <span className="text-xs font-bold uppercase tracking-wide text-neutral-text-secondary">
          Событий в секунду
        </span>
        <span className="text-xs text-neutral-text-secondary">
          последние {depth} с, пик {num(peak)}
          {last !== null ? `, сейчас ${num(last)}` : ""}
        </span>
      </div>
      <div className="flex h-16 items-end gap-px overflow-hidden" aria-hidden>
        {bars.map((bar) => (
          <div
            key={bar.key}
            title={`${bar.events}`}
            className={`min-w-[3px] flex-1 rounded-sm ${
              bar.events > 0 ? "bg-primary" : "bg-gray-100"
            }`}
            style={{ height: `${Math.max(bar.events > 0 ? 6 : 2, (bar.events / peak) * 100)}%` }}
          />
        ))}
      </div>
      <p className="text-xs text-neutral-text-secondary">
        Шкала по времени события у клиента, не по времени записи: столбик встаёт на ту секунду,
        когда в приложении нажали.
      </p>
    </div>
  );
}

/**
 * Разрез «тип объекта × действие»: по карточке на тип, внутри — строки
 * действий.
 *
 * Не матрица: действий пятнадцать, типов девять, и заполнена такая таблица
 * была бы на десятую часть — читать её пришлось бы по пустым клеткам. Карточка
 * показывает только те действия, которые реально приехали.
 */
export function GroupsByEntity({ groups, now }: { groups: LiveGroup[]; now: string | null }) {
  const phone = usePhone();
  if (groups.length === 0) {
    return (
      <Empty
        icon="schedule"
        title="За окно не было ни одного события"
        text="Либо поток и правда тихий, либо события не доезжают до сервиса аналитики. Проверьте, читает ли воркер стрим — до записи в таблицу они здесь не появятся."
      />
    );
  }

  const byType = new Map<string, LiveGroup[]>();
  for (const group of groups) {
    const list = byType.get(group.entity_type) ?? [];
    list.push(group);
    byType.set(group.entity_type, list);
  }
  const cards = [...byType.entries()]
    .map(([type, rows]) => ({
      type,
      rows: [...rows].sort((a, b) => b.events - a.events),
      total: rows.reduce((sum, row) => sum + row.events, 0),
    }))
    .sort((a, b) => b.total - a.total);

  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
      {cards.map((card) => (
        <section
          key={card.type}
          className="flex flex-col gap-3 rounded-xl border border-neutral-border bg-white px-4 py-3"
        >
          <header className="flex items-center gap-2">
            <Icon
              name={ENTITY_ICONS[card.type] ?? FALLBACK_ENTITY_ICON}
              className="text-xl text-primary"
            />
            <h3 className="text-base font-bold text-neutral-text">{entityLabel(card.type)}</h3>
            <span className="ml-auto text-sm font-bold tabular-nums text-neutral-text">
              {num(card.total)}
            </span>
          </header>

          {phone ? (
            // Строка в две линии, а не таблица: четыре колонки в карточке
            // шириной 256px сжимали подпись действия до одного слова.
            <ul className="flex flex-col">
              {card.rows.map((row) => (
                <li key={row.action} className="border-t border-neutral-border/60 py-2">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="min-w-0 text-sm font-medium text-neutral-text">
                      {actionLabel(row.action)}
                    </span>
                    <span className="shrink-0 text-sm font-bold tabular-nums text-neutral-text">
                      {num(row.events)}
                    </span>
                  </div>
                  <div className="mt-0.5 flex flex-wrap gap-x-3 text-xs tabular-nums text-neutral-text-secondary">
                    <span>устройств {num(row.devices)}</span>
                    <span>тишина {silence(row.last_at, now)}</span>
                    <Flags row={row} />
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-xs uppercase tracking-wide text-neutral-text-secondary">
                  <th className="pb-1 text-left font-bold">Действие</th>
                  <th className="pb-1 text-right font-bold">Событий</th>
                  <th className="pb-1 text-right font-bold">Устройств</th>
                  <th className="pb-1 text-right font-bold">Тишина</th>
                </tr>
              </thead>
              <tbody>
                {card.rows.map((row) => (
                  <tr key={row.action} className="border-t border-neutral-border/60">
                    <td className="py-1.5 pr-2">
                      <span className="font-medium text-neutral-text">{actionLabel(row.action)}</span>
                      <Flags row={row} className="ml-1.5 whitespace-nowrap" />
                    </td>
                    <td className="py-1.5 text-right font-bold tabular-nums text-neutral-text">
                      {num(row.events)}
                    </td>
                    <td className="py-1.5 text-right tabular-nums text-neutral-text-secondary">
                      {num(row.devices)}
                    </td>
                    <td className="py-1.5 text-right tabular-nums text-neutral-text-secondary">
                      {silence(row.last_at, now)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      ))}
    </div>
  );
}

/** Пометки «не зачтено» и «нагрузка» — одни на строку таблицы и на строку телефона. */
function Flags({ row, className = "" }: { row: LiveGroup; className?: string }) {
  if (row.not_counted <= 0 && row.test <= 0) return null;
  return (
    <span className={`text-xs text-amber-600 ${className}`}>
      {row.not_counted > 0 ? `не зачтено ${num(row.not_counted)}` : ""}
      {row.not_counted > 0 && row.test > 0 ? ", " : ""}
      {row.test > 0 ? `нагрузка ${num(row.test)}` : ""}
    </span>
  );
}

/** Сколько секунд назад было последнее событие этой пары. */
function silence(lastAt: string, now: string | null): string {
  if (!now) return DASH;
  const diff = (Date.parse(now) - Date.parse(lastAt)) / 1000;
  if (Number.isNaN(diff)) return DASH;
  if (diff < 2) return "сейчас";
  if (diff < 90) return `${Math.round(diff)} с`;
  return `${Math.round(diff / 60)} мин`;
}

/** Топ объектов за окно — по чему именно идёт поток прямо сейчас. */
export function TopEntities({ rows }: { rows: LiveTopEntity[] }) {
  const phone = usePhone();
  if (rows.length === 0) return null;

  if (phone) {
    // Строка вместо таблицы: название с типом слева, событий крупно справа,
    // устройства подстрочником. `MobileObjectList` не подходит — у половины
    // объектов (экран, приложение) ссылки нет вовсе.
    return (
      <section className="flex flex-col gap-1 rounded-xl border border-neutral-border bg-white px-4 py-3">
        <h3 className="text-base font-bold text-neutral-text">Объекты потока</h3>
        <ul className="flex flex-col">
          {rows.map((row) => {
            const href = entityHref(row);
            return (
              <li
                key={`${row.entity_type}-${row.entity_id}`}
                className="flex items-center gap-3 border-t border-neutral-border/60 py-2"
              >
                <span className="min-w-0 flex-1">
                  {href ? (
                    <a href={href} className="block truncate text-sm font-medium text-primary">
                      {entityTitle(row)}
                    </a>
                  ) : (
                    <span className="block truncate text-sm font-medium text-neutral-text">
                      {entityTitle(row)}
                    </span>
                  )}
                  <span className="block truncate text-xs text-neutral-text-secondary">
                    {entityLabel(row.entity_type)} · <span className="font-mono">#{row.entity_id}</span>
                  </span>
                </span>
                <span className="shrink-0 text-right">
                  <span className="block text-base font-bold tabular-nums text-neutral-text">
                    {num(row.events)}
                  </span>
                  <span className="block text-xs tabular-nums text-neutral-text-secondary">
                    устр. {num(row.devices)}
                  </span>
                </span>
              </li>
            );
          })}
        </ul>
      </section>
    );
  }

  return (
    <section className="flex flex-col gap-3 rounded-xl border border-neutral-border bg-white px-4 py-3">
      <h3 className="text-base font-bold text-neutral-text">Объекты потока</h3>
      {/* Телефон: строка на объект, числа справа. Таблица в 520px не влезала. */}
      <ul className="flex flex-col divide-y divide-neutral-border/60 md:hidden">
        {rows.map((row) => {
          const href = entityHref(row);
          return (
            <li key={`${row.entity_type}-${row.entity_id}`} className="flex items-center gap-3 py-2">
              <div className="min-w-0 flex-1">
                {href ? (
                  <a href={href} className="block truncate font-medium text-primary hover:underline">
                    {entityTitle(row)}
                  </a>
                ) : (
                  <span className="block truncate font-medium text-neutral-text">{entityTitle(row)}</span>
                )}
                <span className="text-xs text-neutral-text-secondary">
                  {entityLabel(row.entity_type)} · #{row.entity_id}
                </span>
              </div>
              <div className="shrink-0 text-right">
                <div className="font-bold tabular-nums text-neutral-text">{num(row.events)}</div>
                <div className="text-xs tabular-nums text-neutral-text-secondary">
                  {num(row.devices)} устр.
                </div>
              </div>
            </li>
          );
        })}
      </ul>
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full min-w-[520px] text-sm">
          <thead>
            <tr className="text-xs uppercase tracking-wide text-neutral-text-secondary">
              <th className="pb-1 text-left font-bold">Объект</th>
              <th className="pb-1 text-left font-bold">Тип</th>
              <th className="pb-1 text-right font-bold">Событий</th>
              <th className="pb-1 text-right font-bold">Устройств</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const href = entityHref(row);
              return (
                <tr
                  key={`${row.entity_type}-${row.entity_id}`}
                  className="border-t border-neutral-border/60"
                >
                  <td className="max-w-[380px] truncate py-1.5 pr-3">
                    {href ? (
                      <a href={href} className="font-medium text-primary hover:underline">
                        {entityTitle(row)}
                      </a>
                    ) : (
                      <span className="font-medium text-neutral-text">{entityTitle(row)}</span>
                    )}
                    <span className="ml-1.5 font-mono text-xs text-neutral-text-secondary">
                      #{row.entity_id}
                    </span>
                  </td>
                  <td className="py-1.5 pr-3 text-neutral-text-secondary">
                    {entityLabel(row.entity_type)}
                  </td>
                  <td className="py-1.5 text-right font-bold tabular-nums text-neutral-text">
                    {num(row.events)}
                  </td>
                  <td className="py-1.5 text-right tabular-nums text-neutral-text-secondary">
                    {num(row.devices)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/**
 * Разрез по одному измерению — источник перехода или платформа.
 *
 * Пустое значение показывается строкой «не прислали», а не выбрасывается:
 * «половина событий без source» — это факт о продюсере, ради которого экран и
 * открывают.
 */
export function Dimension({
  title,
  rows,
  hint,
}: {
  title: string;
  rows: LiveDimension[];
  hint: string;
}) {
  const total = rows.reduce((sum, row) => sum + row.events, 0);

  return (
    <section className="flex flex-col gap-2 rounded-xl border border-neutral-border bg-white px-4 py-3">
      <h3 className="text-base font-bold text-neutral-text">{title}</h3>
      {rows.length === 0 ? (
        <p className="text-sm text-neutral-text-secondary">Нет данных за окно.</p>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {rows.map((row) => (
            // На телефоне полоса уходит под подпись во всю ширину: рядом с
            // ней подписи источников оставалось меньше половины строки.
            <li
              key={row.value || "—"}
              className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 sm:flex"
            >
              <span
                className={`min-w-0 truncate text-sm sm:flex-1 ${
                  row.value ? "font-medium text-neutral-text" : "italic text-neutral-text-secondary"
                }`}
              >
                {row.value || "не прислали"}
              </span>
              <span className="col-span-2 h-1.5 w-full overflow-hidden rounded-full bg-gray-100 sm:order-2 sm:w-24 sm:shrink-0">
                <span
                  className="block h-full rounded-full bg-primary"
                  style={{ width: `${total ? (row.events / total) * 100 : 0}%` }}
                />
              </span>
              <span className="shrink-0 text-right text-sm font-bold tabular-nums text-neutral-text sm:order-3 sm:w-14">
                {num(row.events)}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs leading-snug text-neutral-text-secondary">{hint}</p>
    </section>
  );
}

/**
 * Лента событий: самые свежие сверху.
 *
 * Порядок — по времени ПРИЁМА (id), а не по времени события: часы клиента на
 * стенде расходятся с сервером, и строка, приехавшая только что, должна встать
 * сверху, а не провалиться в середину списка по своему `occurred_at`.
 */
export function Feed({
  events,
  now,
  paused,
}: {
  events: LiveEvent[];
  now: string | null;
  paused: boolean;
}) {
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-neutral-border bg-white px-4 py-3">
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-base font-bold text-neutral-text">Лента событий</h3>
        <span className="text-xs text-neutral-text-secondary">
          {paused ? "опрос на паузе" : "новые сверху"}
          {events.length > 0 ? `, ${num(events.length)} на экране` : ""}
        </span>
      </div>

      {events.length === 0 ? (
        <p className="text-sm text-neutral-text-secondary">
          Пока ничего не приехало. Событие появляется здесь через секунды после нажатия в
          приложении: воркер аналитики читает очередь пачками.
        </p>
      ) : (
        <ol className="flex flex-col divide-y divide-neutral-border/60">
          {events.map((event) => (
            <FeedRow key={event.id} event={event} now={now} />
          ))}
        </ol>
      )}
    </section>
  );
}

function FeedRow({ event, now }: { event: LiveEvent; now: string | null }) {
  const lag = (Date.parse(event.created_at) - Date.parse(event.occurred_at)) / 1000;
  const fresh = now ? (Date.parse(now) - Date.parse(event.created_at)) / 1000 < 3 : false;

  return (
    <li className={`flex flex-col gap-1 py-2 ${fresh ? "bg-primary/[0.04]" : ""}`}>
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="font-mono text-xs tabular-nums text-neutral-text-secondary">
          {formatMoscowTime(event.occurred_at)}
        </span>
        <Icon
          name={ENTITY_ICONS[event.entity_type] ?? FALLBACK_ENTITY_ICON}
          className="text-base text-neutral-text-secondary"
        />
        <span className="text-sm font-bold text-neutral-text">{actionLabel(event.action)}</span>
        <span className="min-w-0 truncate text-sm text-neutral-text">{entityTitle(event)}</span>
        <span className="font-mono text-xs text-neutral-text-secondary">#{event.entity_id}</span>

        {!event.counted ? (
          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-bold text-amber-700">
            не зачтено
          </span>
        ) : null}
        {event.weight < 1 ? (
          <span className="rounded bg-amber-50 px-1.5 py-0.5 text-xs font-medium text-amber-700">
            вес {event.weight.toFixed(2).replace(".", ",")}
          </span>
        ) : null}
        {Number.isFinite(lag) && lag >= 1 ? (
          <span className="text-xs text-neutral-text-secondary">
            доехало за {Math.round(lag)} с
          </span>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-neutral-text-secondary">
        <span>
          источник:{" "}
          <span className={event.source ? "font-medium text-neutral-text" : "italic"}>
            {event.source || "не прислали"}
          </span>
        </span>
        <span>
          устройство:{" "}
          <span className="font-mono">
            {event.device_id ? event.device_id.slice(0, 8) : "нет"}
          </span>
        </span>
        <span>
          пользователь: <span className="font-mono">{event.user_id ?? "гость"}</span>
        </span>
      </div>

      {event.attributes ? (
        <code className="block overflow-x-auto whitespace-pre-wrap break-all rounded bg-gray-50 px-2 py-1 font-mono text-xs text-neutral-text-secondary sm:whitespace-pre sm:break-normal">
          {event.attributes}
        </code>
      ) : null}
    </li>
  );
}

/** Пустое состояние блока — словами, а не нулями. */
export function Empty({
  icon,
  title,
  text,
}: {
  icon: IconName;
  title: string;
  text: string;
}) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-neutral-border bg-white px-6 py-10 text-center">
      <Icon name={icon} className="text-3xl text-neutral-text-secondary" />
      <p className="text-base font-bold text-neutral-text">{title}</p>
      <p className="max-w-xl text-sm text-neutral-text-secondary">{text}</p>
    </div>
  );
}

/** Полный список действий для фильтра — порядок словаря, а не алфавитный. */
export const ACTION_OPTIONS = Object.entries(ACTION_LABELS).map(([value, label]) => ({
  value,
  label,
}));
