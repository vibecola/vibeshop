"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { usePhone } from "@/components/cabinet/usePhone";
import { Icon, type IconName } from "@/components/icons";
import {
  companyLabel,
  attributionWindow,
  deliveryLag,
  fetchInstalls,
  formatMoscow,
  isServiceDown,
  ROWS_PAGE_SIZE,
  type CompanyBrief,
  type InstallCompany,
  type InstallsReport,
} from "@/lib/app-installs";
import { DASH, num } from "@/lib/format";

/**
 * Вкладка «По компаниям» экрана /admin/app-installs.
 *
 * Отвечает ровно на тот вопрос, ради которого заведён постбэк AppMetrica:
 * **сколько установок пришло и от какой компании**. Соседняя вкладка считает
 * те же установки по данным магазинов — их там больше, потому что туда попадает
 * и органика, — и складывать два числа нельзя; расхождение объясняется там же.
 * Аудиторные метрики (DAU, сессии, экраны) считает AppMetrica, и второго их
 * счётчика здесь нет намеренно (см. docs/appmetrica-postback.md в api-server).
 *
 * Период приезжает пропом: он общий на обе вкладки и живёт в `AppInstallsClient`.
 * Сами данные тянутся в браузере — период и фильтр по компании человек
 * переключает постоянно, и ставить первый такой поход перед TTFB незачем.
 *
 * Графика по дням на ЭТОЙ вкладке нет, и это не недоделка: дневного агрегата у
 * постбэка не существует, а строить линию по видимой СТРАНИЦЕ строк значило бы
 * нарисовать другой график и выдать его за этот. На вкладке магазинов график
 * есть по обратной причине — там суточные числа и есть исходные данные.
 */

type Props = {
  /** Границы периода, общие с вкладкой магазинов: `YYYY-MM-DD`. */
  from: string;
  to: string;
  /**
   * Начало позже конца. Считается наверху, где живут сами поля дат: своя
   * половина периода бывает перевёрнутой прямо во время набора, и повторять
   * эту проверку на каждой вкладке значило бы завести второе мнение о том,
   * какой период правильный.
   */
  invalidRange: boolean;
};

export function InstallsClient({ from, to, invalidRange }: Props) {
  const [companyFilter, setCompanyFilter] = useState<number | null>(null);
  const [showRows, setShowRows] = useState(false);
  const [offset, setOffset] = useState(0);

  const [report, setReport] = useState<InstallsReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [down, setDown] = useState(false);
  const [error, setError] = useState("");

  // Гонка ответов: переключение периода и фильтра идёт быстрее сети, и ответ на
  // прошлый запрос, придя вторым, перезаписал бы текущий.
  const requestId = useRef(0);

  const load = useCallback(async () => {
    if (invalidRange) return;
    const id = (requestId.current += 1);
    setLoading(true);
    setError("");
    try {
      const data = await fetchInstalls({
        dateFrom: from,
        dateTo: to,
        companyIds: companyFilter === null ? [] : [companyFilter],
        withRows: showRows,
        limit: ROWS_PAGE_SIZE,
        offset,
      });
      if (id !== requestId.current) return;
      setReport(data);
      setDown(false);
    } catch (err) {
      if (id !== requestId.current) return;
      if (isServiceDown(err)) {
        setDown(true);
      } else {
        setError((err as Error).message || "Не удалось загрузить отчёт об установках.");
      }
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [companyFilter, from, invalidRange, offset, showRows, to]);

  useEffect(() => {
    void load();
  }, [load]);

  // Смена периода, компании или самого факта показа строк начинает страницу
  // заново: третья страница прошлой выборки к новой отношения не имеет.
  useEffect(() => {
    setOffset(0);
  }, [from, to, companyFilter, showRows]);

  const byCompany = report?.by_company ?? [];
  const filteredName =
    companyFilter === null
      ? null
      : companyLabel(
          byCompany.find((row) => row.company_id === companyFilter) ?? {
            company_id: companyFilter,
            company_name: "",
          },
        );

  const total = report?.total ?? 0;
  const rows = report?.rows ?? [];
  const pageFrom = total === 0 ? 0 : offset + 1;
  const pageTo = Math.min(offset + rows.length, total);

  return (
    <>
      {down ? (
        <ServiceDown onRetry={() => void load()} />
      ) : invalidRange ? (
        <Notice
          icon="event_busy"
          title="Начало периода позже конца"
          text="Поменяйте даты местами — отчёт считается по включительным границам московских суток."
        />
      ) : (
        <div className="flex flex-col gap-6">
          <p className="text-xs leading-relaxed text-neutral-text-secondary">
            Границы периода — московские сутки, включительно: {from} — {to}. Переходы считает
            наш редирект <span className="font-mono">/r/</span>, установки — постбэк AppMetrica.
            Аудиторные метрики (DAU, сессии, экраны) живут в кабинете AppMetrica; здесь только
            то, чего она посчитать не может, — связь перехода и установки с нашей компанией.
          </p>

          {error ? (
            <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700">
              {error}
            </div>
          ) : null}

          {companyFilter !== null ? (
            <div className="flex flex-wrap items-center gap-2 rounded-xl border border-primary/20 bg-primary/[0.04] px-4 py-3">
              {/* filter_list, а не filter_alt: сабсет иконочного шрифта собирается по
                  именам, найденным в исходниках, и `filter_alt` в текущий
                  material-symbols-subset.woff2 не попал — на его месте
                  показывалось само слово. */}
              <Icon name="filter_list" className="text-xl text-primary" />
              <span className="text-sm font-medium text-neutral-text">
                Только компания{" "}
                <a
                  href={`/admin/companies/${companyFilter}`}
                  className="font-bold text-primary hover:underline"
                >
                  {filteredName}
                </a>
              </span>
              <button
                type="button"
                onClick={() => setCompanyFilter(null)}
                className="ml-auto inline-flex h-9 items-center gap-1.5 rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50"
              >
                <Icon name="close" className="text-lg" />
                Сбросить
              </button>
            </div>
          ) : null}

          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Metric
              icon="ads_click"
              label="Переходов"
              value={report ? num(report.clicks) : null}
              hint="Клики по ссылкам /r/, вместе с ботами — верхняя граница"
            />
            <Metric
              icon="download"
              label="Установок"
              value={report ? num(report.total) : null}
              hint="Переустановка по новой ссылке — новая установка"
            />
            <Metric
              icon="mobile"
              label="Устройств"
              value={report ? num(report.devices) : null}
              hint="Расхождение с установками — первый признак накрутки"
            />
            <Metric
              icon="storefront"
              label="Компаний"
              value={report ? num(byCompany.filter((row) => row.company_id !== null).length) : null}
              hint="Тех, по чьим ссылкам за период были переходы или установки"
            />
          </section>

          <CompanyTable
            rows={byCompany}
            total={total}
            loading={loading && !report}
            selected={companyFilter}
            onSelect={setCompanyFilter}
          />

          <section className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-base font-bold text-neutral-text">Установки по устройствам</h2>
              <button
                type="button"
                onClick={() => setShowRows((prev) => !prev)}
                className="inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
              >
                <Icon name={showRows ? "visibility_off" : "list"} className="text-lg" />
                {showRows ? "Скрыть список" : "Показать список"}
              </button>
            </div>

            {!showRows ? (
              <p className="rounded-xl border border-dashed border-neutral-border bg-white px-5 py-6 text-sm leading-relaxed text-neutral-text-secondary">
                Список отдаётся страницами и нужен для разбора конкретного случая: идентификатор
                устройства из AppMetrica, клик, модель и задержка доставки постбэка. Сводка выше
                считается по всему периоду и от этого списка не зависит.
              </p>
            ) : loading && rows.length === 0 ? (
              <TableSkeleton />
            ) : rows.length === 0 ? (
              <Notice
                icon="inbox"
                title="За период установок нет"
                text="Ни одного постбэка с этими границами не приходило. Возьмите период шире или проверьте, что ссылка в кабинете AppMetrica ведёт на /api/am-callback."
              />
            ) : (
              <>
                <RowsTable rows={rows} onSelectCompany={setCompanyFilter} />
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <span className="text-sm text-neutral-text-secondary">
                    {num(pageFrom)}—{num(pageTo)} из {num(total)}
                  </span>
                  <div className="flex items-center gap-2">
                    <PageButton
                      icon="chevron_left"
                      label="Назад"
                      disabled={offset === 0 || loading}
                      onClick={() => setOffset(Math.max(0, offset - ROWS_PAGE_SIZE))}
                    />
                    <PageButton
                      icon="chevron_right"
                      label="Вперёд"
                      disabled={offset + rows.length >= total || loading}
                      onClick={() => setOffset(offset + ROWS_PAGE_SIZE)}
                    />
                  </div>
                </div>
              </>
            )}
          </section>
        </div>
      )}
    </>
  );
}

// ─────────────────────────────────────────────────────────────

/**
 * Логотип компании или заглушка.
 *
 * `logo_thumbnail`, а не `logo`: в таблице значок 28–40 px, и тянуть ради него
 * полноразмерный файл — это десятки лишних мегабайт на странице с сотней строк.
 * Полный вариант остаётся запасным на случай компании, у которой миниатюры нет.
 *
 * Обычный `<img>`, а не `next/image`: логотипы лежат в S3 на домене, который
 * пришлось бы прописывать в `remotePatterns`, а от оптимизации значка 28 px
 * выигрыш нулевой. Тот же приём, что в карточке `/admin/companies`.
 */
function Logo({ company, size }: { company: CompanyBrief | null | undefined; size: number }) {
  const src = company?.logo_thumbnail || company?.logo || null;
  const box = { width: size, height: size };

  if (!src) {
    return (
      <div
        style={box}
        className="flex shrink-0 items-center justify-center rounded-lg border border-gray-100 bg-[#f0f2f4]"
      >
        <Icon name="storefront" className="text-gray-400" style={{ fontSize: Math.round(size * 0.6) }} />
      </div>
    );
  }
  return (
    <div
      style={box}
      className="shrink-0 overflow-hidden rounded-lg border border-gray-100 bg-white p-0.5"
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={src} alt="" className="size-full object-contain" />
    </div>
  );
}

export function Metric({
  icon,
  label,
  value,
  hint,
}: {
  icon: IconName;
  label: string;
  /** `null` — ещё не загрузилось. Ноль сюда подставлять нельзя. */
  value: string | null;
  hint: string;
}) {
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
      <div className="flex items-center gap-2 text-sm font-medium text-neutral-text-secondary">
        <Icon name={icon} className="text-xl text-primary" />
        {label}
      </div>
      {value === null ? (
        <div className="h-9 w-24 animate-pulse rounded bg-slate-200" />
      ) : (
        <p className="text-3xl font-bold leading-none tracking-tight text-neutral-text">{value}</p>
      )}
      <p className="text-xs leading-relaxed text-neutral-text-secondary">{hint}</p>
    </div>
  );
}

/**
 * Сводка по компаниям: переходы, установки и из чего эти установки состоят.
 *
 * Шапка двухуровневая не ради красоты: Android и iOS — это НЕ две метрики
 * рядом с установками, а разложение одного и того же числа, и «из них» над
 * ними говорит это прямо. Без группировки колонки читаются как четыре
 * независимых счётчика, и первый же вопрос к таблице — «а складывать их с
 * установками надо?».
 *
 * Порядок колонок — порядок событий: перешли → поставили → на чём → сколько
 * устройств. Он же порядок убывания достоверности: переходы считаем мы сами
 * (и пока вместе с ботами), установки приходят постбэком, а разложение по ОС
 * зависит от того, сумела ли AppMetrica атрибуцировать установку вообще.
 *
 * Колонки «Доля» здесь больше нет: с шестью числами в строке полоска сжималась
 * бы в пару пикселей, а сравнение компаний между собой делает сортировка.
 * Процент от общего числа установок стоит под самим числом, где он и нужен.
 */
function CompanyTable({
  rows,
  total,
  loading,
  selected,
  onSelect,
}: {
  rows: InstallCompany[];
  total: number;
  loading: boolean;
  selected: number | null;
  onSelect: (id: number | null) => void;
}) {
  // Телефон: карточка на компанию, четыре числа подписаны словами. Таблица
  // в 820px показывала название и край колонки переходов.
  const phone = usePhone();

  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-base font-bold text-neutral-text">По компаниям</h2>

      {loading ? (
        <TableSkeleton />
      ) : rows.length === 0 ? (
        <Notice
          icon="inbox"
          title="За период ничего нет"
          text="Ни одного перехода по ссылке и ни одного постбэка с этими границами не приходило. Возьмите период шире или проверьте ссылку в кабинете AppMetrica."
        />
      ) : phone ? (
        <div className="flex flex-col gap-2.5">
          {rows.map((row) => {
            const share = total > 0 ? row.installs / total : 0;
            const active = row.company_id !== null && row.company_id === selected;
            return (
              <div
                key={row.company_id ?? "none"}
                className={`rounded-xl border bg-white p-4 shadow-sm ${
                  active ? "border-primary bg-primary/[0.04]" : "border-neutral-border"
                }`}
              >
                <div className="flex items-center gap-3">
                  {row.company_id === null ? (
                    <span className="flex-1 font-medium text-neutral-text-secondary">Без компании</span>
                  ) : (
                    <>
                      <Logo company={row.company} size={36} />
                      <div className="min-w-0 flex-1">
                        <a
                          href={`/admin/companies/${row.company_id}`}
                          className="block truncate font-bold text-neutral-text"
                        >
                          {companyLabel(row)}
                        </a>
                        <span className="text-xs text-neutral-text-secondary">
                          #{row.company_id}
                          {row.company?.name && row.company_name ? ` · ${row.company_name}` : ""}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => onSelect(active ? null : row.company_id)}
                        className="min-h-11 shrink-0 text-xs font-semibold text-primary"
                      >
                        {active ? "снять" : "только эта"}
                      </button>
                    </>
                  )}
                </div>
                <dl className="mt-3 grid grid-cols-4 gap-2 text-center">
                  <div>
                    <dt className="text-[10px] font-bold uppercase tracking-wide text-neutral-text-secondary">Переходы</dt>
                    <dd className="text-sm tabular-nums text-neutral-text">{row.clicks > 0 ? num(row.clicks) : DASH}</dd>
                  </div>
                  <div>
                    <dt className="text-[10px] font-bold uppercase tracking-wide text-neutral-text-secondary">Установок</dt>
                    <dd className="text-sm font-bold tabular-nums text-neutral-text">
                      {num(row.installs)}
                      {total > 0 && row.installs > 0 ? (
                        <span className="ml-1 text-[11px] font-normal text-neutral-text-secondary">
                          {(share * 100).toFixed(share >= 0.1 ? 0 : 1)}%
                        </span>
                      ) : null}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[10px] font-bold uppercase tracking-wide text-neutral-text-secondary">Android / iOS</dt>
                    <dd className="text-sm tabular-nums text-neutral-text-secondary">
                      {row.installs_android > 0 ? num(row.installs_android) : DASH} / {row.installs_ios > 0 ? num(row.installs_ios) : DASH}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[10px] font-bold uppercase tracking-wide text-neutral-text-secondary">Устройств</dt>
                    <dd className="text-sm tabular-nums text-neutral-text-secondary">{row.devices > 0 ? num(row.devices) : DASH}</dd>
                  </div>
                </dl>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-neutral-border bg-white shadow-sm">
          <table className="w-full min-w-[820px] text-sm">
            <thead>
              <tr className="text-left text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary">
                <th className="px-4 pb-1 pt-3 align-bottom" rowSpan={2}>
                  Компания
                </th>
                <th className="px-4 pb-1 pt-3 text-right align-bottom" rowSpan={2}>
                  Переходы
                </th>
                <th className="px-4 pb-1 pt-3 text-right align-bottom" rowSpan={2}>
                  Установок
                </th>
                <th
                  className="border-b border-neutral-border/60 px-4 pb-1 pt-3 text-center text-[11px] font-medium normal-case tracking-normal"
                  colSpan={2}
                >
                  из них по платформе
                </th>
                <th className="px-4 pb-1 pt-3 text-right align-bottom" rowSpan={2}>
                  Устройств
                </th>
              </tr>
              <tr className="border-b border-neutral-border text-left text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary">
                <th className="px-4 pb-3 pt-1 text-right font-semibold">Android</th>
                <th className="px-4 pb-3 pt-1 text-right font-semibold">iOS</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const share = total > 0 ? row.installs / total : 0;
                const active = row.company_id !== null && row.company_id === selected;
                return (
                  <tr
                    key={row.company_id ?? "none"}
                    className={`border-b border-neutral-border/60 last:border-0 ${
                      active ? "bg-primary/[0.05]" : ""
                    }`}
                  >
                    <td className="px-4 py-3">
                      {row.company_id === null ? (
                        <span
                          className="font-medium text-neutral-text-secondary"
                          title="Токен компании в ссылке не разрешился — переход и установка засчитаны, но источник неизвестен"
                        >
                          Без компании
                        </span>
                      ) : (
                        <div className="flex items-center gap-3">
                          <Logo company={row.company} size={40} />
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <a
                                href={`/admin/companies/${row.company_id}`}
                                className="font-bold text-neutral-text transition-colors hover:text-primary"
                              >
                                {companyLabel(row)}
                              </a>
                              <span className="text-xs text-neutral-text-secondary">
                                #{row.company_id}
                              </span>
                            </div>
                            <div className="mt-0.5 flex flex-wrap items-center gap-2">
                              {/* Slug из ссылки рядом с настоящим названием: по
                                  нему компанию находят в рекламном кабинете, где
                                  никакого другого имени не видно. Прячем, когда
                                  подпись и так им и является, — и когда установок
                                  не было вовсе: slug приезжает в постбэке. */}
                              {row.company?.name && row.company_name ? (
                                <span className="font-mono text-[11px] text-neutral-text-secondary">
                                  {row.company_name}
                                </span>
                              ) : null}
                              <button
                                type="button"
                                onClick={() => onSelect(active ? null : row.company_id)}
                                className="text-xs font-semibold text-primary hover:underline"
                              >
                                {active ? "снять фильтр" : "только эта"}
                              </button>
                            </div>
                          </div>
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right align-middle tabular-nums text-neutral-text">
                      {row.clicks > 0 ? num(row.clicks) : DASH}
                    </td>
                    <td className="px-4 py-3 text-right align-middle">
                      <div className="font-bold tabular-nums text-neutral-text">
                        {num(row.installs)}
                      </div>
                      {/* Процент от общего числа установок за период. Только
                          когда есть от чего считать: «0%» под нулём — шум, а не
                          факт. */}
                      {total > 0 && row.installs > 0 ? (
                        <div className="text-[11px] tabular-nums text-neutral-text-secondary">
                          {(share * 100).toFixed(share >= 0.1 ? 0 : 1)}%
                        </div>
                      ) : null}
                    </td>
                    <td className="px-4 py-3 text-right align-middle tabular-nums text-neutral-text-secondary">
                      {row.installs_android > 0 ? num(row.installs_android) : DASH}
                    </td>
                    <td
                      className="px-4 py-3 text-right align-middle tabular-nums text-neutral-text-secondary"
                      title={
                        row.installs_ios === 0 && row.clicks > 0
                          ? "Установок с iPhone здесь нет. Это не значит, что их не было: на iOS атрибуция вероятностная, и несопоставленная установка уходит в строку «Без компании»"
                          : undefined
                      }
                    >
                      {row.installs_ios > 0 ? num(row.installs_ios) : DASH}
                    </td>
                    <td className="px-4 py-3 text-right align-middle tabular-nums text-neutral-text-secondary">
                      {row.devices > 0 ? num(row.devices) : DASH}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <HowToRead />
    </section>
  );
}

/**
 * «Как читать эти числа» — свёрнутый по умолчанию блок.
 *
 * Свёрнутый, потому что читают его один раз, а таблицу смотрят каждый день; но
 * и не выброшенный, потому что без него половина колонок означает не то, что
 * кажется. `<details>` вместо своего аккордеона: открывается без JS, находится
 * поиском по странице и правильно читается скринридером.
 */
function HowToRead() {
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
          <b className="text-neutral-text">Переходы</b> — клики по ссылке{" "}
          <span className="font-mono">/r/…</span>, которую компания раздаёт партнёрам. Считаем их
          мы сами, и пока <b>вместе с ботами</b>: мессенджеры разворачивают ссылку превьюшником,
          туда же ходят антивирусы и сканеры. Это верхняя граница числа людей, а не само число.
        </p>
        <p>
          <b className="text-neutral-text">Установок</b> — то, о чём пришёл постбэк AppMetrica.
          Переустановка по ссылке считается ещё раз, поэтому рядом стоит{" "}
          <b className="text-neutral-text">Устройств</b>: расхождение между ними — первый признак
          накрутки партнёром.
        </p>
        <p>
          <b className="text-neutral-text">Android</b> надёжен: Google Play передаёт параметры
          ссылки внутрь самой установки (Install Referrer), ошибиться там нечем.
        </p>
        <p>
          <b className="text-neutral-text">
            iOS считается иначе, и читать его как Android нельзя.
          </b>{" "}
          Install Referrer на iPhone не существует, поэтому AppMetrica сопоставляет установку с
          переходом вероятностно — по совпадению устройства и времени. Отсюда две вещи:
        </p>
        <ul className="ml-4 flex list-disc flex-col gap-1.5">
          <li>
            прочерк в колонке iOS при живых переходах значит «не сопоставилось», а не «никто не
            поставил»: несопоставленная установка уезжает в строку «Без компании»;
          </li>
          <li>
            те же самые установки Apple считает у себя — в App Store Connect, по метке{" "}
            <span className="font-mono">ct</span> рекламной кампании. Это{" "}
            <b>отдельный счётчик той же установки</b>, а не вторая её половина: складывать его с
            числами этой таблицы нельзя — одна установка попадает и туда, и сюда.
          </li>
        </ul>
        <p>
          Поэтому колонки «конверсия» здесь нет. Переходы и установки за один период — это не
          одни и те же люди (установка приходит позже клика), знаменатель пока с ботами, а часть
          iOS-установок до строки своей компании не доходит.
        </p>
        <p>
          Подпись под названием компании — транслитерированный slug из трекинговой ссылки: то,
          что реально приехало в постбэке, и то, по чему компанию находят в рекламном кабинете.
          Связывает установку с компанией числовой id, имя рядом с ним — подпись для человека.
        </p>
      </div>
    </details>
  );
}

function RowsTable({
  rows,
  onSelectCompany,
}: {
  rows: InstallsReport["rows"];
  onSelectCompany: (id: number) => void;
}) {
  const phone = usePhone();

  if (phone) {
    return (
      <div className="flex flex-col gap-2.5">
        {rows.map((row) => {
          const lag = deliveryLag(row.installed_at, row.received_at);
          const attrWindow = attributionWindow(row.clicked_at, row.installed_at);
          return (
            <div
              key={`${row.device_id}-${row.click_id}-${row.installed_at}`}
              className="rounded-xl border border-neutral-border bg-white p-4 text-sm shadow-sm"
            >
              <div className="flex items-center justify-between gap-3">
                {row.company_id === null ? (
                  <span className="text-neutral-text-secondary">Без компании</span>
                ) : (
                  <button
                    type="button"
                    onClick={() => onSelectCompany(row.company_id as number)}
                    className="flex min-w-0 items-center gap-2 text-left font-medium text-neutral-text"
                  >
                    <Logo company={row.company} size={28} />
                    <span className="truncate">{companyLabel(row)}</span>
                  </button>
                )}
                <span className="shrink-0 text-xs text-neutral-text">{formatMoscow(row.installed_at)}</span>
              </div>
              <div className="mt-2 text-xs text-neutral-text-secondary">
                {row.os || "—"} · {row.device_model || "—"}
              </div>
              <div className="mt-1 font-mono text-[11px] text-neutral-text-secondary">
                {row.device_id} · {row.click_id ? `click ${row.click_id}` : "без click_id"}
                {row.match_type ? ` · ${row.match_type}` : ""}
                {attrWindow ? ` · клик за ${attrWindow} до` : ""}
              </div>
              <div className="mt-1 text-xs text-neutral-text-secondary">
                Постбэк {formatMoscow(row.received_at)}
                {lag ? ` (+${lag})` : ""}
              </div>
            </div>
          );
        })}
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-neutral-border bg-white shadow-sm">
      <table className="w-full min-w-[860px] text-sm">
        <thead>
          <tr className="border-b border-neutral-border text-left text-xs font-semibold uppercase tracking-wider text-neutral-text-secondary">
            <th className="px-4 py-3">Компания</th>
            <th className="px-4 py-3">Устройство</th>
            <th className="px-4 py-3">Платформа</th>
            <th className="px-4 py-3">Установлено</th>
            <th className="px-4 py-3">Постбэк</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const lag = deliveryLag(row.installed_at, row.received_at);
            const attrWindow = attributionWindow(row.clicked_at, row.installed_at);
            return (
              <tr
                key={`${row.device_id}-${row.click_id}-${row.installed_at}`}
                className="border-b border-neutral-border/60 align-top last:border-0"
              >
                <td className="px-4 py-3">
                  {row.company_id === null ? (
                    <span className="text-neutral-text-secondary">Без компании</span>
                  ) : (
                    <button
                      type="button"
                      onClick={() => onSelectCompany(row.company_id as number)}
                      className="flex items-center gap-2 text-left font-medium text-neutral-text transition-colors hover:text-primary"
                    >
                      <Logo company={row.company} size={28} />
                      <span className="min-w-0">{companyLabel(row)}</span>
                    </button>
                  )}
                </td>
                <td className="px-4 py-3">
                  <div className="font-mono text-xs text-neutral-text">{row.device_id}</div>
                  {/* Клик говорит, была ли атрибуция по клику. Ключом
                      дедупликации он быть перестал: на Android его нет никогда
                      (Install Referrer не создаёт объекта клика), и ретраи по
                      нему не схлопывались — теперь это transaction_id, наружу
                      он не отдаётся. */}
                  <div className="mt-0.5 font-mono text-[11px] text-neutral-text-secondary">
                    {row.click_id ? `click ${row.click_id}` : "без click_id"}
                  </div>
                  {/* match_type объясняет ПОЧЕМУ click_id может быть пустым:
                      "referrer" на Android — атрибуция через Google Play
                      Install Referrer, у которой нет объекта клика вовсе. */}
                  {row.match_type ? (
                    <div
                      className="mt-0.5 text-[11px] text-neutral-text-secondary"
                      title="Способ атрибуции AppMetrica (макрос {match_type})"
                    >
                      {row.match_type}
                      {attrWindow ? (
                        <span
                          className="ml-1.5"
                          title="Окно атрибуции: сколько прошло от клика до установки. Длинное окно на fingerprint — признак, что матчинг подобрал чужой клик"
                        >
                          · клик за {attrWindow} до
                        </span>
                      ) : null}
                    </div>
                  ) : null}
                </td>
                <td className="px-4 py-3">
                  <div className="text-neutral-text">{row.os || "—"}</div>
                  <div className="mt-0.5 text-xs text-neutral-text-secondary">
                    {row.device_model || "—"}
                  </div>
                </td>
                <td className="whitespace-nowrap px-4 py-3 text-neutral-text">
                  {formatMoscow(row.installed_at)}
                </td>
                <td className="whitespace-nowrap px-4 py-3">
                  <div className="text-neutral-text-secondary">{formatMoscow(row.received_at)}</div>
                  {lag ? (
                    <div
                      className="mt-0.5 text-xs text-neutral-text-secondary"
                      title="Задержка доставки постбэка: сколько он пролежал в ретраях AppMetrica"
                    >
                      +{lag}
                    </div>
                  ) : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function PageButton({
  icon,
  label,
  disabled,
  onClick,
}: {
  icon: IconName;
  label: string;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className="inline-flex h-10 items-center gap-1.5 rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-white"
    >
      <Icon name={icon} className="text-lg" />
      {label}
    </button>
  );
}

export function Notice({ icon, title, text }: { icon: IconName; title: string; text: string }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-neutral-border bg-white px-8 py-12 text-center">
      <Icon name={icon} className="text-[40px] text-neutral-text-secondary" />
      <h3 className="text-lg font-bold text-neutral-text">{title}</h3>
      <p className="max-w-[520px] text-sm leading-relaxed text-neutral-text-secondary">{text}</p>
    </div>
  );
}

/**
 * Аналитика лежит — заглушка на весь экран, а не строка над пустой таблицей: ни
 * сводки, ни списка сейчас нет, и нули вместо них были бы худшим из возможных
 * ответов.
 */
function ServiceDown({ onRetry }: { onRetry: () => void }) {
  return (
    <section className="flex flex-col items-center gap-4 rounded-2xl border border-amber-200 bg-amber-50/50 px-6 py-12 text-center">
      <div className="flex size-16 items-center justify-center rounded-2xl bg-amber-100 text-amber-600">
        <Icon name="cloud_off" className="text-[34px]" />
      </div>
      <div className="max-w-xl">
        <h2 className="text-xl font-bold text-neutral-text">Аналитика временно недоступна</h2>
        <p className="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
          Не получается получить отчёт об установках. Сами постбэки при этом не теряются:
          api-server принимает их и складывает в очередь, разбор идёт отдельным сервисом.
        </p>
      </div>
      <button
        type="button"
        onClick={onRetry}
        className="inline-flex h-11 items-center justify-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-all hover:bg-gray-50"
      >
        <Icon name="refresh" className="text-xl" />
        Обновить
      </button>
    </section>
  );
}

function TableSkeleton() {
  return (
    <div className="flex animate-pulse flex-col gap-3 rounded-xl border border-neutral-border bg-white p-5 shadow-sm">
      {[0, 1, 2, 3, 4].map((i) => (
        <div key={i} className="flex items-center gap-4">
          <div className="h-4 w-40 rounded bg-slate-200" />
          <div className="h-4 w-16 rounded bg-slate-200" />
          <div className="h-2 flex-1 rounded-full bg-slate-200" />
        </div>
      ))}
    </div>
  );
}
