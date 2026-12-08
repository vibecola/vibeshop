"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { Card } from "@/components/analytics/Card";
import { PERIODS as PERIOD_OPTIONS } from "@/components/analytics/DetailHeader";
import { PillGroup, SegmentedControl } from "@/components/analytics/SegmentedControl";
import { Unavailable, useFailureLog } from "@/components/analytics/States";
import { Icon } from "@/components/icons";
import { num, periodLabel } from "@/lib/format";
import {
  DEFAULT_DAYS,
  PROJECTS_PAGE_SIZE,
  PROJECT_SORTS,
  PROJECT_TYPE_LABELS,
  fetchProjects,
  type ProjectRow,
  type ProjectSort,
  type ProjectType,
} from "@/lib/expert-analytics";

import { ProjectRows, SectionSkeleton, emptyText } from "../ui";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Все работы с числами: поиск, сортировка, фильтр по типу, страницы.
 *
 * Поиск идёт на сервер, а не фильтрует уже приехавшие строки. Причина не в
 * объёме портфолио — оно невелико, — а в том, что список приходит из аналитики
 * и содержит только работы с событиями: фильтруя его на месте, мы искали бы по
 * подмножеству и отвечали «ничего не найдено» про работу, которая есть, просто
 * её ни разу не показали. Сервер сужает набор id ДО похода в аналитику, и
 * поиск находит в том числе такие.
 *
 * Страница листается кнопкой «Показать ещё», а не номерами: у списка нет
 * устойчивого порядка между сортировками (у долей свой порог значимости, и
 * набор строк меняется вместе с ней), и номер страницы в такой выдаче не
 * значит ничего.
 */

const TYPE_FILTERS: { value: ProjectType | "all"; label: string }[] = [
  { value: "all", label: "Все типы" },
  { value: "design_project", label: PROJECT_TYPE_LABELS.design_project },
  { value: "architectural_solution", label: PROJECT_TYPE_LABELS.architectural_solution },
  { value: "landscape_project", label: PROJECT_TYPE_LABELS.landscape_project },
];

export function ProjectsClient() {
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [sort, setSort] = useState<ProjectSort>("views");
  const [type, setType] = useState<ProjectType | "all">("all");
  const [searchText, setSearchText] = useState("");
  const [query, setQuery] = useState("");

  const [items, setItems] = useState<ProjectRow[] | null>(null);
  const [total, setTotal] = useState(0);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const log = useFailureLog();

  // У каждого запроса свой номер: ответ применяется, только если он последний.
  // При быстром вводе в поиск ответ раннего запроса легко приходит позже и без
  // этой проверки перезаписал бы актуальную выдачу.
  const requestId = useRef(0);

  const load = useCallback(
    async (offset: number) => {
      const id = ++requestId.current;
      setBusy(true);
      try {
        const data = await fetchProjects(days, sort, {
          offset,
          q: query,
          projectType: type === "all" ? null : type,
        });
        if (id !== requestId.current) return;
        // «Показать ещё» дописывает страницу, смена фильтра — заменяет список.
        setItems((prev) =>
          offset > 0 && prev ? [...prev, ...(data.items ?? [])] : (data.items ?? []),
        );
        setTotal(data.total);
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
    [days, sort, type, query, log],
  );

  useEffect(() => {
    void load(0);
  }, [load]);

  // Ввод в поиск обновляет запрос с задержкой: 300 мс — та же пауза, что на
  // портфолио, чтобы поиск в кабинете вёл себя одинаково везде.
  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery((prev) => (prev === searchText.trim() ? prev : searchText.trim()));
    }, 300);
    return () => clearTimeout(timer);
  }, [searchText]);

  const retry = useCallback(() => load(0), [load]);

  const shown = items?.length ?? 0;
  const hasMore = shown > 0 && shown < total;
  const hint = PROJECT_SORTS.find((option) => option.value === sort)?.hint ?? "";

  return (
    <PageColumn>
      <header className="flex flex-col gap-4">
        {/* Обычная ссылка, а не history.back(): на список заходят и по прямому
            адресу, и кнопка, которая в этом случае уводит с сайта, ведёт себя
            непредсказуемо. */}
        <Link
          href="/expert/analytics"
          className="flex w-fit items-center gap-1 text-[13px] font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text"
        >
          <Icon name="chevron_left" className="text-[18px]" />
          Вся аналитика
        </Link>

        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold leading-tight tracking-tight text-neutral-text md:text-3xl">
              Работы в цифрах
            </h1>
            <p className="mt-1.5 text-sm text-neutral-text-secondary">
              {periodLabel(days)} · дни по московскому времени
            </p>
          </div>
          <SegmentedControl
            ariaLabel="Период"
            options={PERIOD_OPTIONS}
            value={days}
            onChange={setDays}
          />
        </div>
      </header>

      {failed ? (
        <Unavailable onRetry={retry} />
      ) : (
        <Card title="Все работы" hint={hint}>
          <div className="mt-4 flex flex-col gap-3">
            <div className="relative w-full sm:max-w-xs">
              <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
                <Icon name="search" className="text-xl text-gray-400" />
              </div>
              <input
                value={searchText}
                onChange={(event) => setSearchText(event.target.value)}
                type="text"
                aria-label="Поиск по работам"
                placeholder="Поиск по названию..."
                className="block w-full rounded-lg border-none bg-[#f0f2f4] py-2.5 pl-10 pr-3 text-sm text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
              />
            </div>

            <PillGroup
              ariaLabel="Сортировка работ"
              options={PROJECT_SORTS}
              value={sort}
              onChange={setSort}
            />
            <PillGroup
              ariaLabel="Тип работы"
              options={TYPE_FILTERS}
              value={type}
              onChange={setType}
            />
          </div>

          {items === null ? (
            <div className="mt-6">
              <SectionSkeleton rows={1} />
            </div>
          ) : (
            <div
              className={`transition-opacity ${busy ? "opacity-60" : ""}`}
              aria-busy={busy}
            >
              <ProjectRows items={items} sort={sort} />

              {!items.length ? (
                <p className="mt-6 text-center text-[13.5px] leading-relaxed text-neutral-text-secondary">
                  {query
                    ? "По этому запросу работ не нашлось. Поиск идёт по названию."
                    : emptyText(sort)}
                </p>
              ) : (
                <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
                  <p className="text-[12.5px] text-neutral-text-secondary">
                    Показано {num(shown)} из {num(total)}
                  </p>
                  {hasMore ? (
                    <button
                      type="button"
                      onClick={() => load(shown)}
                      disabled={busy}
                      className="h-10 rounded-lg border-[1.5px] border-neutral-border px-5 text-sm font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text disabled:opacity-50"
                    >
                      Показать ещё {num(Math.min(PROJECTS_PAGE_SIZE, total - shown))}
                    </button>
                  ) : null}
                </div>
              )}
            </div>
          )}
        </Card>
      )}
    </PageColumn>
  );
}
