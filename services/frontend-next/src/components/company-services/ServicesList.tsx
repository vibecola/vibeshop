"use client";

import { useEffect, useMemo, useState } from "react";

import { PageColumn } from "@/components/cabinet/PageColumn";
import { Icon } from "@/components/icons/Icon";
import type { CompanyScope } from "@/lib/company-profile";
import {
  FALLBACK_META,
  kindTitle,
  loadServices,
  loadServicesMeta,
  rub,
  servicesPage,
  unitTitle,
  type CompanyService,
  type ServicesMeta,
} from "@/lib/company-services";
import { tablistKeyDown } from "@/components/cabinet/tablist";

/**
 * Список услуг — как список товаров: заголовок с «Добавить», поиск, вкладки и
 * сетка карточек; по нажатию — страница услуги.
 *
 * Прежде все услуги стояли раскрытыми карточками на одном экране. С фото,
 * сроками, «что входит» и этапами каждая выросла до полутора экранов, и без
 * поиска список из десятка услуг превращался в прокрутку до нужной.
 *
 * Список целиком приходит одним запросом и фильтруется в браузере: услуг у
 * компании не больше `max_services` (20), и отдельный поиск на сервере был
 * бы запросом ради двадцати строк. Вкладки — типы услуг, и только те, что у
 * компании есть: пустая вкладка «Монтаж 0» — вопрос без ответа.
 *
 * Кабинет и админка — один код: различие в `scope` (адрес ручек и страниц) и
 * в заголовке, который админка подаёт свой, с крошками.
 */

type Props = {
  scope: CompanyScope;
  title?: string;
  intro?: string;
  breadcrumbs?: React.ReactNode;
};

type State =
  | { status: "loading" }
  | { status: "error" }
  | { status: "ready"; services: CompanyService[]; meta: ServicesMeta };

function normalize(text: string): string {
  return text.toLocaleLowerCase("ru").replace(/ё/g, "е");
}

export function ServicesList({
  scope,
  title = "Услуги",
  intro = "Выезд, замер, пошив, монтаж и всё, что вы делаете помимо продажи товаров",
  breadcrumbs,
}: Props) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<string>("all");
  const base = servicesPage(scope);

  async function load() {
    setState({ status: "loading" });
    const [services, meta] = await Promise.all([loadServices(scope), loadServicesMeta()]);
    if (services === null) {
      setState({ status: "error" });
      return;
    }
    setState({ status: "ready", services, meta: meta ?? FALLBACK_META });
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scope]);

  const services = state.status === "ready" ? state.services : [];
  const meta = state.status === "ready" ? state.meta : FALLBACK_META;

  // Вкладки — только типы, которые у компании есть, в порядке справочника.
  const tabs = useMemo(() => {
    const counts = new Map<string, number>();
    for (const service of services) counts.set(service.kind, (counts.get(service.kind) ?? 0) + 1);
    const present = meta.kinds
      .filter((item) => counts.has(item.value))
      .map((item) => [item.value, item.title, counts.get(item.value) ?? 0] as const);
    return [["all", "Все", services.length] as const, ...present];
  }, [services, meta]);

  // Выбранный тип мог исчезнуть — последнюю услугу этого типа удалили.
  const activeKind = tabs.some(([value]) => value === kind) ? kind : "all";

  const found = useMemo(() => {
    const needle = normalize(query.trim());
    return services.filter((service) => {
      if (activeKind !== "all" && service.kind !== activeKind) return false;
      if (!needle) return true;
      const haystack = [service.name, service.description ?? "", ...service.included].join(" ");
      return normalize(haystack).includes(needle);
    });
  }, [services, query, activeKind]);

  const full = services.length >= meta.max_services;
  const drafts = services.filter((service) => !service.is_published).length;

  return (
    <>
      <PageColumn bleed topBar gap={false}>
        <div className="flex flex-col gap-3 px-4 pt-3 md:gap-4 md:px-0 md:pt-6">
          {breadcrumbs}
          <div className="flex items-baseline justify-between gap-3 md:items-center">
            <div className="min-w-0">
              <h1 className="text-2xl font-bold leading-7 tracking-tight text-neutral-text md:text-4xl">
                {title}
              </h1>
              <p className="mt-0.5 hidden text-sm text-neutral-text-secondary md:block">{intro}</p>
              {state.status === "ready" && services.length > 0 ? (
                <span className="mt-0.5 block text-[13px] text-neutral-text-secondary">
                  <span className="md:hidden">{services.length} из {meta.max_services}</span>
                  {drafts > 0 ? (
                    <span className="text-amber-700">
                      <span className="md:hidden"> · </span>
                      {drafts === 1
                        ? "1 черновик, в приложении не виден"
                        : `Черновиков: ${drafts}, в приложении не видны`}
                    </span>
                  ) : null}
                </span>
              ) : null}
            </div>
            <div className="hidden shrink-0 items-center gap-2 md:flex">
              <AddLink href={`${base}/new`} disabled={full || state.status !== "ready"} />
            </div>
          </div>

          {state.status === "ready" && services.length > 0 ? (
            <>
              <div className="relative md:max-w-md">
                <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3">
                  <Icon name="search" className="text-xl text-gray-400" />
                </div>
                <input
                  type="search"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Поиск по названию и описанию"
                  aria-label="Поиск услуг"
                  className="block h-11 w-full rounded-[10px] border-none bg-[#f0f2f4] pl-10 pr-3 text-sm text-gray-900 placeholder:text-gray-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
                />
              </div>

              {tabs.length > 2 ? (
                <div
                  role="tablist"
      onKeyDown={tablistKeyDown}
                  aria-label="Тип услуги"
                  className="flex gap-1 overflow-x-auto rounded-[10px] bg-[#f0f2f4] p-1 md:self-start"
                >
                  {tabs.map(([value, label, count]) => {
                    const on = activeKind === value;
                    return (
                      <button
                        key={value}
                        type="button"
                        role="tab"
                        aria-selected={on}
                        onClick={() => setKind(value)}
                        className={`flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-[7px] px-3 text-[13px] transition-colors duration-fast ease-out md:px-4 ${
                          on
                            ? "bg-white font-bold text-primary shadow-sm"
                            : "font-medium text-gray-500 hover:text-gray-900"
                        }`}
                      >
                        <span className="truncate">{label}</span>
                        <span
                          className={`shrink-0 text-xs tabular-nums ${
                            on ? "text-primary/65" : "text-gray-400"
                          }`}
                        >
                          {count}
                        </span>
                      </button>
                    );
                  })}
                </div>
              ) : null}
            </>
          ) : null}
        </div>

        {state.status === "loading" ? (
          <div className="grid grid-cols-2 gap-3 px-4 pt-3 md:grid-cols-3 md:gap-6 md:px-0 md:pt-6">
            {Array.from({ length: 6 }, (_, index) => (
              <CardSkeleton key={index} />
            ))}
          </div>
        ) : state.status === "error" ? (
          <EmptyState
            icon="refresh"
            title="Услуги не загрузились"
            text="Проверьте соединение и попробуйте ещё раз."
            action={
              <button
                type="button"
                onClick={() => void load()}
                className="inline-flex h-11 items-center gap-2 rounded-xl bg-[#f0f2f4] px-4 text-sm font-bold text-primary transition-colors hover:bg-gray-200"
              >
                <Icon name="refresh" className="text-lg" />
                Повторить
              </button>
            }
          />
        ) : services.length === 0 ? (
          <EmptyState
            icon="design_services"
            title="Услуг пока нет"
            text="Выезд дизайнера, замер, пошив, монтаж, ремонт. Добавьте то, что делаете помимо продажи товаров: клиенты увидят это на странице компании в приложении."
            action={
              <a
                href={`${base}/new`}
                className="mt-1 inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95"
              >
                <Icon name="add" className="text-[22px]" />
                Добавить услугу
              </a>
            }
          />
        ) : found.length === 0 ? (
          <EmptyState
            icon="search_off"
            title="Ничего не нашлось"
            text={
              query.trim()
                ? `По запросу «${query.trim()}» услуг нет. Проверьте написание или сбросьте поиск.`
                : "Услуг этого типа нет."
            }
            action={
              <button
                type="button"
                onClick={() => {
                  setQuery("");
                  setKind("all");
                }}
                className="inline-flex h-11 items-center gap-2 rounded-xl bg-[#f0f2f4] px-4 text-sm font-bold text-primary transition-colors hover:bg-gray-200"
              >
                Сбросить поиск
              </button>
            }
          />
        ) : (
          <div className="grid grid-cols-2 gap-3 px-4 pt-3 md:grid-cols-3 md:gap-6 md:px-0 md:pt-6">
            {found.map((service) => (
              <ServiceCard key={service.id} service={service} meta={meta} href={`${base}/${service.id}`} />
            ))}
          </div>
        )}

        {state.status === "ready" && full ? (
          <p className="px-4 pt-6 text-center text-[13px] text-neutral-text-secondary md:px-0">
            Добавлено {meta.max_services} услуг, это максимум. Чтобы добавить новую, удалите одну из
            старых.
          </p>
        ) : null}
      </PageColumn>

      {/* «Добавить» на телефоне — под пальцем, как у товаров. */}
      {state.status === "ready" && !full && services.length > 0 ? (
        <a
          href={`${base}/new`}
          aria-label="Добавить услугу"
          className="fixed bottom-[calc(var(--nav-bar-space)_+_1rem_+_var(--vv-bottom))] right-4 z-30 flex size-14 items-center justify-center rounded-2xl bg-primary text-white shadow-[0_6px_16px_rgba(19,127,236,0.34),0_2px_4px_rgba(17,20,24,0.1)] transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95 md:hidden"
        >
          <Icon name="add" className="text-[28px]" />
        </a>
      ) : null}
    </>
  );
}

function AddLink({ href, disabled }: { href: string; disabled: boolean }) {
  const className =
    "flex h-10 shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-[background-color,scale] duration-fast ease-settle";
  if (disabled) {
    return (
      <span aria-disabled="true" className={`${className} cursor-not-allowed opacity-50`}>
        <Icon name="add" className="text-xl" />
        Добавить услугу
      </span>
    );
  }
  return (
    <a href={href} className={`${className} hover:bg-primary-dark active:scale-95`}>
      <Icon name="add" className="text-xl" />
      Добавить услугу
    </a>
  );
}

/**
 * Карточка услуги — та же анатомия, что у товара: обложка 4:3, название, тип,
 * цена. Под ценой — условия цены: для «Бесплатно» это самое важное, что о ней
 * надо знать («при заказе от 30 000 ₽»).
 */
function ServiceCard({
  service,
  meta,
  href,
}: {
  service: CompanyService;
  meta: ServicesMeta;
  href: string;
}) {
  const cover = service.images[0];
  const unit = unitTitle(service.unit, meta);
  const draft = !service.is_published;

  return (
    <a
      href={href}
      title={service.name}
      // Черновик — пунктир и серый фон, как у товара: его видит только компания.
      className={`group flex flex-col overflow-hidden rounded-xl border transition-shadow duration-base ease-out md:transition-all md:hover:-translate-y-1 ${
        draft
          ? "border-dashed border-gray-300 bg-gray-50"
          : "border-gray-100 bg-white shadow-sm md:hover:shadow-md"
      }`}
    >
      <div className="relative aspect-[4/3] w-full overflow-hidden bg-[#f0f2f4]">
        {cover ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={cover.thumbnail_url || cover.url}
            alt=""
            loading="lazy"
            className="size-full object-cover md:transition-transform md:duration-drift md:group-hover:scale-105"
          />
        ) : (
          <div className="flex size-full items-center justify-center">
            <Icon name="design_services" className="text-4xl text-gray-300 md:text-5xl" />
          </div>
        )}
        {draft ? (
          <>
            {/* Вуаль поверх фото, а не opacity на всей плитке: название и цену
                черновика читать надо так же, как у остальных. */}
            <span className="pointer-events-none absolute inset-0 bg-gray-50/55" aria-hidden="true" />
            <span className="absolute left-1.5 top-1.5 z-10 inline-flex items-center gap-1 rounded-md bg-gray-500 py-0.5 pl-1.5 pr-2 text-[11px] font-bold leading-[15px] text-white">
              <Icon name="draft" className="shrink-0 text-[13px]" />
              Черновик
            </span>
          </>
        ) : null}
        {service.images.length > 1 ? (
          <span className="absolute bottom-1.5 right-1.5 rounded-md bg-black/55 px-1.5 py-0.5 text-[11px] font-bold tabular-nums text-white">
            {service.images.length} фото
          </span>
        ) : null}
      </div>

      <div className="flex flex-1 flex-col gap-1 p-2.5 md:gap-1.5 md:p-4">
        <h3 className="line-clamp-2 text-[13px] font-bold leading-[17px] text-neutral-text md:text-[15px] md:leading-5">
          {service.name}
        </h3>
        <p className="truncate text-[11px] leading-[15px] text-neutral-text-secondary md:text-xs">
          {kindTitle(service.kind, meta)}
        </p>
        <div className="mt-auto flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5 pt-1">
          {service.price_type === "free" ? (
            <b className="text-[15px] font-bold text-emerald-600 md:text-base">Бесплатно</b>
          ) : service.price_type === "on_request" || !service.price_rub ? (
            <span className="text-[13px] font-bold text-neutral-text-secondary">
              Цена по запросу
            </span>
          ) : (
            <>
              <b className="whitespace-nowrap text-[15px] font-bold tracking-[-0.01em] text-neutral-text md:text-base">
                {service.price_type === "from" ? (
                  <span className="mr-0.5 text-xs font-medium text-gray-500">от</span>
                ) : null}
                {rub(service.price_rub)}
              </b>
              {unit ? <span className="text-xs text-gray-500">{unit}</span> : null}
            </>
          )}
        </div>
        {service.price_note ? (
          <p className="line-clamp-2 text-[11px] leading-[15px] text-gray-400 md:text-xs">
            {service.price_note}
          </p>
        ) : null}
      </div>
    </a>
  );
}

function CardSkeleton() {
  return (
    <div className="overflow-hidden rounded-xl border border-gray-100 bg-white">
      <div className="aspect-[4/3] w-full animate-pulse bg-gray-200" />
      <div className="flex flex-col gap-1.5 p-2.5 md:p-4">
        <div className="h-3 w-[92%] animate-pulse rounded bg-gray-200" />
        <div className="h-3 w-[64%] animate-pulse rounded bg-gray-200" />
        <div className="mt-0.5 h-3.5 w-[45%] animate-pulse rounded bg-gray-200" />
      </div>
    </div>
  );
}

function EmptyState({
  icon,
  title,
  text,
  action,
}: {
  icon: "refresh" | "design_services" | "search_off";
  title: string;
  text: string;
  action: React.ReactNode;
}) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3.5 px-8 py-16 text-center">
      <div className="flex size-[88px] items-center justify-center rounded-[22px] bg-[#f0f2f4]">
        <Icon name={icon} className="text-[44px] text-gray-400" />
      </div>
      <div className="flex flex-col gap-1.5">
        <p className="text-[19px] font-bold leading-6 text-neutral-text">{title}</p>
        <p className="max-w-sm text-sm leading-5 text-neutral-text-secondary">{text}</p>
      </div>
      {action}
    </div>
  );
}
