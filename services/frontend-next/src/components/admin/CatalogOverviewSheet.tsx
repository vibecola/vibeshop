"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons/Icon";
import { DASH, num, pct, plural } from "@/lib/format";
import { formatPrice } from "@/lib/products";
import {
  fetchCatalogOverview,
  type CatalogOverview,
  type CompanyShare,
  type OverviewTarget,
} from "@/lib/admin-catalog-overview";
import { donutSlices, gapRows } from "@/lib/admin-catalog-overview-logic";

import { DonutChart, sliceColor } from "./DonutChart";
import { QualityBadge, QualityLegend } from "./QualityBadge";

/**
 * Обзор ветки категории или всего каталога: кто сколько занял, насколько
 * заполнены карточки, какие цены и сколько внимания.
 *
 * Одна шторка на два входа — строка дерева категорий и шапка `/admin/products`.
 * Разница только в `categoryId`: у каталога целиком он `null`.
 *
 * Ответ применяется, только если он последний: шторку могут закрыть и открыть
 * на другой категории раньше, чем приехал первый ответ.
 */

type Props = {
  target: OverviewTarget | null;
  onClose: () => void;
  /** Есть только у обзора категории: у всего каталога шторки товаров нет. */
  onShowProducts?: (target: { id: number; name: string }) => void;
};

type State = "loading" | "ready" | "error";

export function CatalogOverviewSheet({ target, onClose, onShowProducts }: Props) {
  // Пока шторка уезжает вниз, `target` уже `null`: держим последний, иначе из-под
  // пальца уезжала бы пустая рамка.
  const shown = useRef<OverviewTarget | null>(null);
  if (target) shown.current = target;
  const current = target ?? shown.current;

  const [data, setData] = useState<CatalogOverview | null>(null);
  const [state, setState] = useState<State>("loading");
  const [attempt, setAttempt] = useState(0);
  const [active, setActive] = useState<string | null>(null);
  const requestId = useRef(0);
  const phone = usePhone();

  // Сброс синхронно, в теле рендера, а не в эффекте: иначе один кадр между
  // сменой заголовка и приходом эффекта показывал бы обзор прежней категории
  // под уже новым названием.
  const targetKey = target ? target.categoryId : undefined;
  const lastTargetKey = useRef<number | null | undefined>(undefined);
  if (target && targetKey !== lastTargetKey.current) {
    lastTargetKey.current = targetKey;
    setData(null);
    setState("loading");
    setActive(null);
  }

  useEffect(() => {
    if (!target) return;
    const id = ++requestId.current;
    setState("loading");
    setActive(null);
    fetchCatalogOverview(target.categoryId)
      .then((result) => {
        if (id !== requestId.current) return;
        setData(result);
        setState("ready");
      })
      .catch(() => {
        if (id === requestId.current) setState("error");
      });
  }, [target, attempt]);

  const title = current?.categoryId === null ? "Обзор каталога" : `Обзор «${current?.name ?? ""}»`;
  const subtitle =
    state === "ready" && data?.category ? data.category.path : "Считая вложенные подкатегории";

  return (
    <BottomSheet
      open={target !== null}
      onClose={onClose}
      wide
      title={title}
      subtitle={current?.categoryId === null ? "Опубликованные товары с категорией" : subtitle}
    >
      {state === "loading" ? <OverviewSkeleton /> : null}

      {state === "error" ? (
        <div className="flex flex-col items-center gap-4 py-16 text-center">
          <Icon name="error" className="text-4xl text-red-400" />
          <p className="text-sm font-semibold text-neutral-text">Не удалось загрузить обзор</p>
          <button
            type="button"
            onClick={() => setAttempt((n) => n + 1)}
            className="flex items-center gap-1.5 text-sm font-semibold text-primary transition-colors hover:text-primary-dark"
          >
            <Icon name="refresh" className="text-base" />
            Повторить
          </button>
        </div>
      ) : null}

      {state === "ready" && data && data.total_products === 0 ? (
        <p className="py-16 text-center text-sm text-neutral-text-secondary">
          В этой ветке нет опубликованных товаров.
        </p>
      ) : null}

      {state === "ready" && data && data.total_products > 0 ? (
        <div className="flex flex-col gap-6">
          <Tiles data={data} />
          <Shares data={data} active={active} onActive={setActive} />
          <Gaps data={data} />
          <Companies companies={data.companies} total={data.total_products} phone={phone} />
          {onShowProducts && current?.categoryId !== null && current ? (
            <button
              type="button"
              onClick={() => onShowProducts({ id: current.categoryId as number, name: current.name })}
              className="flex h-11 items-center justify-center gap-2 rounded-lg border border-gray-200 text-sm font-semibold text-neutral-text transition-colors hover:bg-gray-50"
            >
              <Icon name="inventory_2" className="text-lg" />
              Показать товары
            </button>
          ) : null}
        </div>
      ) : null}
    </BottomSheet>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <h3 className="text-sm font-bold text-neutral-text">{title}</h3>
      {children}
    </section>
  );
}

function Tiles({ data }: { data: CatalogOverview }) {
  const tiles = [
    { label: "Товаров", value: num(data.total_products) },
    { label: "Компаний", value: num(data.companies.length) },
    {
      label: "Средний балл",
      value: data.quality.average === null ? DASH : num(Math.round(data.quality.average)),
    },
    {
      label: "Показы и открытия за 30 дней",
      value: `${num(data.attention_30d.impressions)} / ${num(data.attention_30d.views)}`,
    },
  ];
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      {tiles.map((tile) => (
        <div key={tile.label} className="rounded-xl bg-[#f0f2f4] p-3">
          <p className="text-xl font-bold text-neutral-text">{tile.value}</p>
          <p className="mt-0.5 text-xs text-neutral-text-secondary">{tile.label}</p>
        </div>
      ))}
    </div>
  );
}

function Shares({
  data,
  active,
  onActive,
}: {
  data: CatalogOverview;
  active: string | null;
  onActive: (key: string | null) => void;
}) {
  const slices = donutSlices(data.companies, data.total_products);
  return (
    <Section title="Чьи товары">
      <div className="flex flex-col items-center gap-5 sm:flex-row sm:items-start">
        <DonutChart slices={slices} total={data.total_products} active={active} onActive={onActive} />
        <ul className="flex w-full min-w-0 flex-col gap-1" onPointerLeave={() => onActive(null)}>
          {slices.map((slice) => (
            <li
              key={slice.key}
              onPointerEnter={() => onActive(slice.key)}
              className={`flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm transition-colors ${
                active === slice.key ? "bg-gray-100" : ""
              }`}
            >
              <span
                className="size-3 shrink-0 rounded-sm"
                style={{ background: sliceColor(slice.slot) }}
              />
              <span className="min-w-0 flex-1 truncate text-neutral-text">{slice.label}</span>
              <span className="shrink-0 tabular-nums text-neutral-text-secondary">
                {num(slice.value)} · {pct(slice.share)}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </Section>
  );
}

function Gaps({ data }: { data: CatalogOverview }) {
  const rows = gapRows(data.quality.gaps, data.rated_products);
  const unrated = data.total_products - data.rated_products;
  return (
    <Section title="Чего не хватает карточкам">
      {data.rated_products === 0 ? (
        <p className="text-sm text-neutral-text-secondary">
          Балла пока нет ни у одного товара. Он считается раз в сутки.
        </p>
      ) : (
        <div className="flex flex-col gap-2.5">
          {rows.map((row) => (
            <div key={row.key}>
              <div className="flex items-baseline justify-between gap-3 text-sm">
                <span className="truncate text-neutral-text">{row.label}</span>
                <span className="shrink-0 tabular-nums text-neutral-text-secondary">
                  {num(row.count)} · {pct(row.share) ?? DASH}
                </span>
              </div>
              <div className="mt-1 h-2 overflow-hidden rounded-full bg-[#f0f2f4]">
                <div
                  className="h-full rounded-full bg-primary"
                  style={{ width: `${row.count === 0 ? 0 : Math.max((row.share ?? 0) * 100, 1.2)}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      )}
      {unrated > 0 && data.rated_products > 0 ? (
        <p className="text-xs text-neutral-text-secondary">
          Ещё без балла: {plural(unrated, "товар", "товара", "товаров")}. Балл считается раз в сутки.
        </p>
      ) : null}
    </Section>
  );
}

function priceRange(company: CompanyShare): { median: string; range: string } {
  if (company.price_median === null) return { median: DASH, range: "" };
  return {
    median: formatPrice(Math.round(company.price_median)),
    range:
      company.price_min !== null && company.price_max !== null
        ? `от ${formatPrice(Math.round(company.price_min))} до ${formatPrice(Math.round(company.price_max))}`
        : "",
  };
}

function Companies({
  companies,
  total,
  phone,
}: {
  companies: CompanyShare[];
  total: number;
  phone: boolean;
}) {
  const anyScore = companies.some((c) => c.quality_average !== null);

  return (
    <Section title="Компании">
      {phone ? (
        <ul className="flex flex-col gap-2">
          {companies.map((company) => {
            const price = priceRange(company);
            return (
              <li key={company.company_id} className="rounded-xl border border-gray-100 p-3">
                <div className="flex items-baseline justify-between gap-3">
                  <span className="min-w-0 truncate text-sm font-semibold text-neutral-text">
                    {company.name}
                  </span>
                  <QualityBadge score={company.quality_average} />
                </div>
                <p className="mt-1 text-xs text-neutral-text-secondary">
                  {plural(company.products, "товар", "товара", "товаров")} · {pct(company.products / total)}
                </p>
                <p className="mt-1 text-xs text-neutral-text-secondary">
                  Цена в середине: {price.median}
                  {price.range ? `, ${price.range}` : ""}
                </p>
                <p className="mt-1 text-xs text-neutral-text-secondary">
                  За 30 дней: показы {num(company.impressions_30d)}, открытия {num(company.views_30d)}, в корзину {num(company.cart_30d)}
                </p>
              </li>
            );
          })}
        </ul>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-left text-sm">
            <thead className="text-xs text-neutral-text-secondary">
              <tr className="border-b border-gray-100">
                <th className="py-2 pr-3 font-medium">Компания</th>
                <th className="py-2 pr-3 text-right font-medium">Товаров</th>
                <th className="py-2 pr-3 text-right font-medium">% товаров</th>
                <th className="py-2 pr-3 text-right font-medium">Балл</th>
                <th className="py-2 pr-3 text-right font-medium">Цена в середине</th>
                <th className="py-2 pr-3 text-right font-medium">Показы</th>
                <th className="py-2 pr-3 text-right font-medium">Открытия</th>
                <th className="py-2 text-right font-medium">В корзину</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {companies.map((company) => {
                const price = priceRange(company);
                return (
                  <tr key={company.company_id} className="border-b border-gray-50">
                    <td className="max-w-[220px] truncate py-2 pr-3 text-neutral-text">{company.name}</td>
                    <td className="py-2 pr-3 text-right">{num(company.products)}</td>
                    <td className="py-2 pr-3 text-right">{pct(company.products / total)}</td>
                    <td className="py-2 pr-3 text-right">
                      <QualityBadge score={company.quality_average} />
                    </td>
                    <td className="py-2 pr-3 text-right" title={price.range || undefined}>
                      {price.median}
                    </td>
                    <td className="py-2 pr-3 text-right">{num(company.impressions_30d)}</td>
                    <td className="py-2 pr-3 text-right">{num(company.views_30d)}</td>
                    <td className="py-2 text-right">{num(company.cart_30d)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {anyScore ? <QualityLegend /> : null}
    </Section>
  );
}

function OverviewSkeleton() {
  return (
    <div className="flex animate-pulse flex-col gap-6">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className="h-16 rounded-xl bg-gray-200" />
        ))}
      </div>
      <div className="flex items-center gap-5">
        <div className="size-[176px] shrink-0 rounded-full bg-gray-200" />
        <div className="flex flex-1 flex-col gap-2">
          {Array.from({ length: 5 }, (_, i) => (
            <div key={i} className="h-4 rounded bg-gray-200" style={{ width: `${80 - i * 10}%` }} />
          ))}
        </div>
      </div>
    </div>
  );
}
