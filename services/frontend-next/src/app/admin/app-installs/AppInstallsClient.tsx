"use client";

import { useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { Tabs } from "@/components/admin/Tabs";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { DateField } from "@/components/ui/DateField";
import { periodRange } from "@/lib/format";

import { InstallsClient } from "./InstallsClient";
import { StoreInstallsTab } from "./StoreInstallsTab";

/**
 * Каркас экрана /admin/app-installs: две вкладки над одним периодом.
 *
 * Вкладки, а не два экрана, потому что вопрос один — «сколько установок», — а
 * ответов на него ровно два, и они не сходятся:
 *
 *  * **По магазинам** — счётчик App Store и Google Play. Все установки, включая
 *    органику, с разбивкой по платформам и по суткам, но без компаний: магазину
 *    наша компания неизвестна;
 *  * **По компаниям** — постбэк AppMetrica. Только те установки, что трекер
 *    сумел приписать партнёрской ссылке, зато с компанией и устройством.
 *
 * Держать их порознь значило бы предложить человеку самому догадаться, почему
 * два экрана про установки показывают разные числа. Рядом это объясняется один
 * раз, в блоке «Как читать эти числа» на вкладке магазинов.
 *
 * **Период общий и живёт здесь.** Обе вкладки — отчёты за диапазон дат, и две
 * копии выбора периода разъехались бы на первой правке: человек выставил бы
 * месяц на одной вкладке, перешёл на другую и увидел там неделю, не поняв
 * почему. Поля дат стоят в шапке страницы, то есть выше вкладок, и это
 * говорит, что они относятся к обеим.
 */

/** Значение пресета «Всё время». Отрицательное, чтобы не спутать с числом дней. */
const ALL_TIME = -1;

/**
 * Начало «всего времени» для вкладки компаний — раньше первой установки.
 * Вкладке магазинов его не передают вовсе: там начало выбирает сервер, по первым
 * собранным суткам, иначе график открывался бы месяцами пустоты.
 */
const ALL_TIME_FROM = "2025-01-01";

const PERIODS = [
  { value: 7, label: "7 дней" },
  { value: 30, label: "30 дней" },
  { value: 90, label: "90 дней" },
  { value: ALL_TIME, label: "Всё время" },
  { value: 0, label: "Свой период" },
] as const;

const DEFAULT_DAYS = 30;

const TABS = [
  { value: "stores" as const, label: "По магазинам" },
  { value: "companies" as const, label: "По компаниям" },
];

type Tab = (typeof TABS)[number]["value"];

type Props = {
  /** Сегодняшняя дата по Москве — верхняя граница полей «свой период». */
  today: string;
};

export function AppInstallsClient({ today }: Props) {
  const [tab, setTab] = useState<Tab>("stores");
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [custom, setCustom] = useState(() => periodRange(DEFAULT_DAYS));

  const allTime = days === ALL_TIME;
  const range =
    days === 0
      ? custom
      : allTime
        ? { from: ALL_TIME_FROM, to: periodRange(1).to }
        : periodRange(days);
  const { from, to } = range;
  // Своя половина периода может оказаться перевёрнутой прямо во время набора
  // даты: отчёт на date_to < date_from отвечает ошибкой, и показывать её
  // человеку как «сервис недоступен» было бы враньём.
  const invalidRange = from > to;

  const selectPeriod = (value: number) => {
    // Переход на «свой период» подставляет границы текущего пресета — иначе
    // человек увидел бы пустые поля и отчёт, исчезнувший вместе с ними.
    if (value === 0 && days !== 0) setCustom(allTime ? range : periodRange(days));
    setDays(value);
  };

  return (
    <AdminPage
      title="Установки приложения"
      description="Сколько установок у приложения: по данным магазинов и по партнёрским ссылкам компаний"
      actions={
        <div className="flex w-full flex-col items-start gap-2 self-start sm:w-auto sm:items-end sm:self-auto">
          <SegmentedControl
            options={PERIODS}
            value={days}
            onChange={selectPeriod}
            ariaLabel="Период"
            stretch
          />
          {days === 0 ? (
            // Даты делят строку пополам: два поля по 150px с тире между ними
            // на 320px переносились, и «Конец» уезжал под «Начало».
            <div className="flex w-full items-center gap-2 sm:w-auto">
              <DateField
                tone="compact"
                value={custom.from}
                max={today}
                range={{ to: custom.to }}
                onChange={(from) => setCustom((prev) => ({ ...prev, from }))}
                ariaLabel="Начало периода"
                className="h-10 font-medium shadow-sm"
                wrapperClassName="min-w-0 flex-1 sm:w-40 sm:flex-none"
              />
              <span className="text-sm text-neutral-text-secondary">—</span>
              <DateField
                tone="compact"
                value={custom.to}
                max={today}
                range={{ from: custom.from }}
                onChange={(to) => setCustom((prev) => ({ ...prev, to }))}
                ariaLabel="Конец периода"
                className="h-10 font-medium shadow-sm"
                wrapperClassName="min-w-0 flex-1 sm:w-40 sm:flex-none"
              />
            </div>
          ) : null}
        </div>
      }
    >
      <div className="flex flex-col gap-6">
        <Tabs value={tab} options={TABS} onChange={setTab} ariaLabel="Вид отчёта об установках" />

        {/*
          Вкладка размонтируется вместе с переключением, и это намеренно: каждая
          держит своё состояние (страница списка устройств, выбранная платформа
          графика), а её отчёт всё равно перезапрашивается на смену периода.
          Прятать вторую через CSS значило бы держать в памяти и опрашивать обе.
        */}
        {tab === "stores" ? (
          <StoreInstallsTab
            from={from}
            to={to}
            allTime={allTime}
            invalidRange={invalidRange}
          />
        ) : (
          <InstallsClient from={from} to={to} invalidRange={invalidRange} />
        )}
      </div>
    </AdminPage>
  );
}
