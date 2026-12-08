"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { FilterField, FiltersButton, FiltersSheet } from "@/components/admin/FiltersSheet";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import { useToast } from "@/components/ui/Toast";
import {
  ACTOR_KINDS,
  ENTITY_TYPES,
  fetchActivity,
  fetchActivityActors,
  fetchActivitySummary,
  SOURCE_LABELS,
  type ActivityActorSummary,
  type ActivityEvent,
  type ActivitySubject,
  type ActivitySummary,
} from "@/lib/activity";
import { dayLabel, groupByDay } from "@/lib/activity-period";

import { ActionFilter } from "./ActionFilter";
import { EventCard } from "./EventCard";
import {
  hasFilters,
  patchQuery,
  readState,
  requestFilters,
  SUBJECT_KEYS,
  type FilterValue,
  type ScreenState,
} from "./filters";
import { FilterSelect } from "@/components/admin/FilterSelect";
import { OwnerHeader, SidePanel } from "./OwnerPanel";
import { ActorsPanel, DayHeader, Placeholder, Skeleton, type LoadState } from "./parts";
import { PeriodBar, PeriodDates } from "./PeriodBar";
import { SubjectSearch } from "./SubjectSearch";

/**
 * Журнал действий — /admin/activity.
 *
 * Экран отвечает на два разных вопроса, и путать их нельзя. «Что делал вот этот
 * администратор» — это фильтр по автору действия. «Что происходило с этой
 * компанией» — фильтр по владельцу объекта: правку товара админом «за компанию»
 * ищут в истории компании, а не в его собственной. Поиск наверху ставит один
 * из двух в зависимости от того, кого нашли.
 *
 * Отбор живёт в адресе (`filters.ts`), лента и сводка грузятся по одному и тому
 * же отбору. Сводка не обязательна: её сбой гасит числа, но не ленту.
 *
 * Подписи действий берутся из ответов сервера, здесь их нет. Второй набор
 * формулировок разъехался бы с серверным на первом же новом действии.
 *
 * Страницы листаются курсором, а не номерами: таблица растёт вечно, и «страница
 * 40» на ней означала бы перечитывание всех предыдущих.
 */

const VIEWS = [
  { value: "feed", label: "Лента" },
  { value: "actors", label: "Авторы" },
] as const;

type View = (typeof VIEWS)[number]["value"];

const SOURCES = Object.entries(SOURCE_LABELS).map(([value, label]) => ({ value, label }));

const NO_ACTIONS: string[] = [];

export function ActivityClient() {
  const toast = useToast();
  const router = useRouter();
  const searchParams = useSearchParams();
  const phone = usePhone();

  const [view, setView] = useState<View>("feed");
  // Две шторки телефона: фильтры и колонка «Кто менял». На широком экране обе
  // стоят на странице, и состояния у них нет.
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [panelOpen, setPanelOpen] = useState(false);
  const [items, setItems] = useState<ActivityEvent[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [state, setState] = useState<LoadState>("loading");
  const [error, setError] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);
  const [summary, setSummary] = useState<ActivitySummary | null>(null);
  const [actors, setActors] = useState<ActivityActorSummary[]>([]);
  const [actorsState, setActorsState] = useState<LoadState>("loading");

  // Строка адреса целиком — зависимость загрузки. Объект отбора пересоздаётся
  // на каждый рендер и в зависимостях дал бы бесконечный цикл.
  const query = searchParams.toString();
  const screen = useMemo<ScreenState>(() => readState(query), [query]);
  const filters = screen.filters;

  // Гонка ответов: отбор переключается быстрее сети, и ответ на прошлый запрос,
  // придя вторым, перезаписал бы текущий список.
  const requestId = useRef(0);

  const load = useCallback(async (current: ScreenState) => {
    const id = (requestId.current += 1);
    const request = requestFilters(current);
    setState("loading");
    setSummary(null);
    fetchActivitySummary(request)
      .then((data) => {
        if (id === requestId.current) setSummary(data);
      })
      .catch(() => {
        // Сводка не обязательна: без неё лента остаётся, пропадают только числа.
      });
    try {
      const page = await fetchActivity({ filters: request });
      if (id !== requestId.current) return;
      setItems(page.items);
      setCursor(page.next_cursor);
      setState("ready");
    } catch (e) {
      if (id !== requestId.current) return;
      setError(e instanceof Error ? e.message : "Не удалось загрузить журнал.");
      setState("error");
    }
  }, []);

  useEffect(() => {
    void load(screen);
  }, [screen, load]);

  useEffect(() => {
    if (view !== "actors") return;
    let alive = true;
    setActorsState("loading");
    fetchActivityActors()
      .then((rows) => {
        if (!alive) return;
        setActors(rows);
        setActorsState("ready");
      })
      .catch(() => {
        if (alive) setActorsState("error");
      });
    return () => {
      alive = false;
    };
  }, [view]);

  const loadMore = useCallback(async () => {
    if (!cursor) return;
    const id = requestId.current;
    setLoadingMore(true);
    try {
      const page = await fetchActivity({ filters: requestFilters(screen), cursor });
      if (id !== requestId.current) return;
      // Склейка по id: страница курсором не может повторить строку, но защита
      // стоит дёшево, а дубль в ленте выглядел бы как второе такое же действие.
      setItems((prev) => {
        const seen = new Set(prev.map((row) => row.id));
        return [...prev, ...page.items.filter((row) => !seen.has(row.id))];
      });
      setCursor(page.next_cursor);
    } catch (e) {
      toast(e instanceof Error ? e.message : "Не удалось загрузить ещё.", "error");
    } finally {
      setLoadingMore(false);
    }
  }, [cursor, screen, toast]);

  /**
   * Поставить или снять условия, сохранив остальные.
   *
   * Принимает набор, а не одну пару, и это не удобство: два вызова подряд
   * собирали бы адрес из одного и того же снимка `query`, и второй затирал бы
   * первый. Ровно так терялся `entity_type` у ссылки «вся история объекта».
   */
  const setFilters = useCallback(
    (patch: Record<string, FilterValue>) => {
      const next = patchQuery(query, patch);
      router.replace(next ? `/admin/activity?${next}` : "/admin/activity", { scroll: false });
      setView("feed");
    },
    [query, router],
  );

  const pickSubject = useCallback(
    (subject: ActivitySubject) => {
      const reset = clearSubjects();
      const key =
        subject.kind === "company"
          ? "company_id"
          : subject.kind === "specialist"
            ? "specialist_id"
            : "actor_user_id";
      setFilters({ ...reset, [key]: subject.id });
    },
    [setFilters],
  );

  const clearFilters = useCallback(() => {
    router.replace("/admin/activity", { scroll: false });
  }, [router]);

  // Постоянная пустая ссылка, а не `[]` на каждый рендер: шторка сбрасывает
  // отметки при смене этого значения, и пришедшая сводка стирала бы галочки,
  // которые человек как раз расставляет.
  const selectedActions = filters.action ?? NO_ACTIONS;
  const owner = summary?.owner ?? null;
  const ownerKey = owner && owner.kind !== "actor" ? `${owner.kind}_id` : null;
  const days = useMemo(() => groupByDay(items), [items]);
  const now = new Date();

  const chips = buildChips(screen, summary);
  const sheetCount = countSheetFilters(screen);

  // Отборы, которые на телефоне уезжают в шторку. Контролы те же, что в ряду
  // на широком экране: у одного отбора не может быть двух поведений.
  const actionFilter = (
    <ActionFilter
      summary={summary}
      selected={selectedActions}
      onApply={(actions) => setFilters({ action: actions })}
    />
  );
  const entityFilter = (
    <FilterSelect
      label="Тип объекта"
      value={filters.entity_type ?? ""}
      options={ENTITY_TYPES}
      onChange={(value) => setFilters({ entity_type: value || null, entity_id: null })}
    />
  );
  const actorKindFilter = (
    <FilterSelect
      label="Роль автора"
      value={filters.actor_kind ?? ""}
      options={ACTOR_KINDS}
      anyLabel="любая"
      onChange={(value) => setFilters({ actor_kind: value || null })}
    />
  );
  const sourceFilter = (
    <FilterSelect
      label="Откуда"
      value={filters.source ?? ""}
      options={SOURCES}
      anyLabel="отовсюду"
      onChange={(value) => setFilters({ source: value || null })}
    />
  );

  // Подпись кнопки, которая на телефоне открывает колонку сводки: у владельца
  // это «кто менял», у автора — «с чем работал», как и заголовки самой колонки.
  const byActor = owner?.kind === "actor";
  const panelTitle = byActor ? "С чем работал" : "Кто менял";
  const panelCount = summary
    ? owner?.kind === "actor"
      ? summary.entities.length
      : summary.actors.length
    : null;

  return (
    <AdminPage
      title="Журнал действий"
      description="Кто что изменил: товары, статьи, проекты, профили, настройки и входы."
    >
      <div className="flex flex-wrap items-center gap-3">
        <SubjectSearch onPick={pickSubject} />
        <SegmentedControl
          options={VIEWS}
          value={view}
          onChange={setView}
          ariaLabel="Вид журнала"
          stretch
        />
        {/* На телефоне сброс стоит последним чипом в ряду отбора: здесь он
            занимал бы третью строку над лентой один. */}
        {hasFilters(screen) && !phone ? (
          <button
            type="button"
            onClick={clearFilters}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-neutral-border bg-white px-3 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
          >
            <Icon name="close" className="text-base" />
            Сбросить отбор
          </button>
        ) : null}
      </div>

      {view === "actors" ? (
        <ActorsPanel
          actors={actors}
          state={actorsState}
          onPick={(id) => setFilters({ ...clearSubjects(), actor_user_id: id })}
        />
      ) : (
        <>
          {owner ? <OwnerHeader owner={owner} summary={summary} /> : null}

          <div className="flex flex-col gap-3">
            {phone ? (
              // Снаружи остаются период и две кнопки; остальные отборы — в
              // шторке. Шесть строк по 40px отодвигали ленту за экран.
              <>
                <PeriodBar
                  period={screen.period}
                  from={screen.from}
                  to={screen.to}
                  onFilters={setFilters}
                  dates={false}
                />
                <div className="flex gap-2">
                  <FiltersButton
                    count={sheetCount}
                    onClick={() => setFiltersOpen(true)}
                    className="min-w-0 flex-1 justify-center"
                  />
                  {owner ? (
                    <button
                      type="button"
                      onClick={() => setPanelOpen(true)}
                      aria-haspopup="dialog"
                      className="flex h-11 min-w-0 flex-1 items-center justify-center gap-1.5 rounded-lg border border-neutral-border bg-white px-3.5 text-sm font-bold text-neutral-text transition-colors hover:border-gray-300"
                    >
                      <Icon
                        name={byActor ? "category" : "groups"}
                        className="shrink-0 text-xl"
                      />
                      <span className="truncate">
                        {panelTitle}
                        {panelCount !== null ? ` · ${panelCount}` : ""}
                      </span>
                    </button>
                  ) : null}
                </div>
              </>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <PeriodBar
                  period={screen.period}
                  from={screen.from}
                  to={screen.to}
                  onFilters={setFilters}
                />
                {actionFilter}
                {entityFilter}
                {actorKindFilter}
                {sourceFilter}
              </div>
            )}

            {chips.length > 0 || (phone && hasFilters(screen)) ? (
              <div className="flex flex-wrap gap-2">
                {chips.map((chip) => (
                  <button
                    key={chip.label}
                    type="button"
                    onClick={() => setFilters(chip.clear)}
                    className="inline-flex h-9 items-center gap-1.5 rounded-full bg-primary/10 px-3 text-[13px] font-bold text-primary transition-colors hover:bg-primary/15 md:h-8"
                  >
                    {chip.label}
                    <Icon name="close" className="text-sm" />
                  </button>
                ))}
                {phone && hasFilters(screen) ? (
                  <button
                    type="button"
                    onClick={clearFilters}
                    className="inline-flex h-9 items-center gap-1.5 rounded-full border border-neutral-border bg-white px-3 text-[13px] font-bold text-neutral-text transition-colors hover:bg-gray-50"
                  >
                    <Icon name="close" className="text-sm" />
                    Сбросить всё
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>

          <div
            className={
              owner
                ? "grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]"
                : "flex flex-col"
            }
          >
            <div className="flex min-w-0 flex-col gap-3">
              {state === "loading" ? <Skeleton /> : null}

              {state === "error" ? (
                <Placeholder icon="cloud_off" title={error}>
                  <button
                    type="button"
                    onClick={() => void load(screen)}
                    className="inline-flex h-10 items-center gap-2 rounded-lg border border-neutral-border bg-white px-4 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
                  >
                    <Icon name="refresh" className="text-lg" />
                    Повторить
                  </button>
                </Placeholder>
              ) : null}

              {state === "ready" && items.length === 0 ? (
                <Placeholder icon="history" title="Событий нет">
                  <p className="max-w-md text-sm text-neutral-text-secondary">
                    {hasFilters(screen)
                      ? "По такому отбору записей не нашлось. Снимите часть условий или возьмите период шире."
                      : "За последние 7 дней действий не было. Возьмите период шире."}
                  </p>
                </Placeholder>
              ) : null}

              {state === "ready" && items.length > 0 ? (
                <>
                  {days.map((day) => (
                    <section key={day.key} className="flex flex-col gap-3">
                      <DayHeader label={dayLabel(day.key, now)} />
                      {day.items.map((event) => (
                        <EventCard
                          key={event.id}
                          event={event}
                          onFilters={setFilters}
                          hideOwner={
                            ownerKey === "company_id"
                              ? event.company?.id === owner?.id
                              : ownerKey === "specialist_id"
                                ? event.specialist?.id === owner?.id
                                : false
                          }
                        />
                      ))}
                    </section>
                  ))}

                  {cursor ? (
                    <button
                      type="button"
                      onClick={() => void loadMore()}
                      disabled={loadingMore}
                      className="mx-auto inline-flex h-11 items-center gap-2 rounded-lg border border-neutral-border bg-white px-5 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      {loadingMore ? "Загружаем…" : "Показать ещё"}
                    </button>
                  ) : (
                    <p className="text-center text-sm text-neutral-text-secondary">
                      Это все записи по такому отбору.
                    </p>
                  )}
                </>
              ) : null}
            </div>

            {owner && !phone ? (
              <SidePanel owner={owner} summary={summary} onFilters={setFilters} />
            ) : null}
          </div>

          {phone ? (
            <FiltersSheet
              open={filtersOpen}
              onClose={() => setFiltersOpen(false)}
              count={sheetCount}
              onReset={() => setFilters(clearSheetFilters())}
            >
              {/* Без подписей сверху: у этих контролов подпись стоит внутри
                  («Тип объекта: любой»), и вторая над ними читалась бы эхом. */}
              {actionFilter}
              {entityFilter}
              {actorKindFilter}
              {sourceFilter}
              <FilterField label="Свой период">
                <div className="flex flex-col gap-2">
                  <PeriodDates from={screen.from} to={screen.to} onFilters={setFilters} />
                </div>
              </FilterField>
            </FiltersSheet>
          ) : null}

          {phone && owner ? (
            // Та же колонка, что стоит рядом с лентой на широком экране: ниже
            // `lg` она уезжала под всю ленту, и до «Кто менял» было не дойти.
            <BottomSheet
              open={panelOpen}
              onClose={() => setPanelOpen(false)}
              title={panelTitle}
              subtitle={owner.name ?? undefined}
            >
              <SidePanel
                owner={owner}
                summary={summary}
                flat
                onFilters={(patch) => {
                  setPanelOpen(false);
                  setFilters(patch);
                }}
              />
            </BottomSheet>
          ) : null}
        </>
      )}
    </AdminPage>
  );
}

/** Отборы шторки телефона: то, что на широком экране стоит в ряду после периода. */
function clearSheetFilters(): Record<string, FilterValue> {
  return {
    action: null,
    entity_type: null,
    entity_id: null,
    actor_kind: null,
    source: null,
    period: null,
    from: null,
    to: null,
  };
}

/** Число на кнопке «Фильтры»: сколько отборов из шторки отличается от пустого. */
function countSheetFilters({ filters, period, from, to }: ScreenState): number {
  return (
    Number(Boolean(filters.action?.length)) +
    Number(Boolean(filters.entity_type)) +
    Number(Boolean(filters.actor_kind)) +
    Number(Boolean(filters.source)) +
    Number(period === "custom" && Boolean(from || to))
  );
}

/**
 * Новый «кого смотрим» снимает прежнего и сужения внутри него: остаться с
 * отбором по объекту другой компании значило бы показать пустую ленту.
 */
function clearSubjects(): Record<string, FilterValue> {
  return Object.fromEntries([...SUBJECT_KEYS, "entity_id", "job_id"].map((key) => [key, null]));
}

function actionTitle(action: string, summary: ActivitySummary | null): string {
  return summary?.actions.find((a) => a.action === action)?.title ?? action;
}

const MONTH = new Intl.DateTimeFormat("ru-RU", { timeZone: "UTC", day: "numeric", month: "long" });

function dateText(day: string): string {
  return MONTH.format(new Date(`${day}T12:00:00Z`));
}

/**
 * Чипы — условия, которых не видно в самих отборах: кого смотрим, какой объект
 * и задача, какие действия, свой период. Снимаются нажатием.
 */
function buildChips(
  screen: ScreenState,
  summary: ActivitySummary | null,
): { label: string; clear: Record<string, FilterValue> }[] {
  const { filters } = screen;
  const chips: { label: string; clear: Record<string, FilterValue> }[] = [];
  const ownerName = (kind: string, id: number) =>
    summary?.owner?.kind === kind && summary.owner.id === id && summary.owner.name
      ? summary.owner.name
      : String(id);

  if (filters.company_id) {
    chips.push({
      label: `Компания: ${ownerName("company", filters.company_id)}`,
      clear: { company_id: null },
    });
  }
  if (filters.specialist_id) {
    chips.push({
      label: `Специалист: ${ownerName("specialist", filters.specialist_id)}`,
      clear: { specialist_id: null },
    });
  }
  if (filters.actor_user_id) {
    // Для автора сводка называет его только без владельца в отборе: при обоих
    // карточка над лентой про владельца, и имя автора там не приходит.
    chips.push({
      label: `Автор: ${ownerName("actor", filters.actor_user_id)}`,
      clear: { actor_user_id: null },
    });
  }
  if (filters.entity_id) {
    chips.push({ label: `Объект: ${filters.entity_id}`, clear: { entity_id: null } });
  }
  if (filters.job_id) {
    // Полный UUID в чипе не читается. Начала хватает, чтобы сверить с задачей
    // на экране импорта, а целиком номер лежит в адресе.
    chips.push({
      label: `Задача импорта: ${filters.job_id.slice(0, 8)}`,
      clear: { job_id: null },
    });
  }
  if (filters.action?.length) {
    chips.push({
      label: `Действие: ${filters.action.map((a) => actionTitle(a, summary)).join(", ")}`,
      clear: { action: null },
    });
  }
  if (screen.period === "custom" && (screen.from || screen.to)) {
    const from = screen.from ? `с ${dateText(screen.from)}` : "";
    const to = screen.to ? `по ${dateText(screen.to)}` : "";
    chips.push({
      label: `Период: ${[from, to].filter(Boolean).join(" ")}`,
      clear: { period: null, from: null, to: null },
    });
  }
  return chips;
}
