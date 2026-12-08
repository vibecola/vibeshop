/* eslint-disable @next/next/no-img-element */
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";

import { JsonLd } from "@/components/JsonLd";
import { PriceOffer } from "@/components/product/PriceOffer";
import { SITE_ORIGIN } from "@/lib/env";
import {
  CATEGORY_MAX_PAGE,
  CATEGORY_PAGE_SIZE,
  categoryIntro,
  categoryTrail,
  loadCategoryFacts,
  loadCategoryProducts,
  loadCategoryTree,
  priceRange,
  productCount,
  type CategoryFacts,
  type CategoryProduct,
  type CategoryTree,
  type PublicCategory,
} from "@/lib/public-categories";
import { idFromSegment } from "@/lib/public-url";
import { breadcrumbs } from "@/lib/schema";
import { OG_BANNER } from "@/lib/seo";
import { formatPrice } from "@/lib/shortlinks";

import { PublicFrame } from "../../../components/PublicFrame";

/**
 * Категория каталога: `/catalog/kategoriya/{слова}-{id}?page=N`.
 *
 * Зачем она: по запросам вида «инженерная доска французская ёлочка» поиск
 * ведёт на страницу раздела, а не на одну карточку, и до этой страницы у
 * сайта таких не было вовсе — 26 тысяч товаров без единого раздела над ними
 * (Search Console, ноябрь 2026). Заодно это путь краулера к товарам: раньше
 * их находили только в sitemap.
 *
 * **Адрес сверяется с названием**, как у товара: номер ищет категорию, слова —
 * подпись, старые слова получают 308. Категория без публичных товаров — 404,
 * а не пустая страница.
 *
 * **Страницы листинга — обычные ссылки `?page=N`**, каждая со своим
 * canonical: поисковик должен дойти по ним до каждого товара. Первая страница
 * живёт без параметра, `?page=1` переадресуется на неё.
 *
 * **Рендер на каждый запрос.** Параметр страницы делает её динамической; это
 * два запроса к Typesense (дерево — из кэша модуля), дешевле, чем кажется.
 */

type Props = {
  params: Promise<{ slug: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

type Resolved = {
  tree: CategoryTree;
  category: PublicCategory;
  trail: PublicCategory[];
  page: number;
};

function pageOf(raw: string | string[] | undefined): number | null {
  if (raw === undefined) return 1;
  if (typeof raw !== "string" || !/^[1-9][0-9]{0,3}$/.test(raw)) return null;
  return Number(raw);
}

function pageHref(category: PublicCategory, page: number): string {
  return page === 1 ? category.path : `${category.path}?page=${page}`;
}

async function resolve(props: Props): Promise<Resolved> {
  const { slug } = await props.params;
  const id = idFromSegment(slug);
  if (id === null) notFound();

  const tree = await loadCategoryTree();
  // «Не знаем» — это 5xx, а не 404: иначе краулер выкинет из индекса весь
  // каталог из-за одной минуты недоступного поиска.
  if (!tree) throw new Error("Typesense не отдал дерево категорий");
  const category = tree.byId.get(id);
  if (!category) notFound();

  const page = pageOf((await props.searchParams).page);
  if (page === null || page > CATEGORY_MAX_PAGE) notFound();

  if (`/catalog/kategoriya/${slug}` !== category.path || (await props.searchParams).page === "1") {
    permanentRedirect(pageHref(category, page));
  }
  return { tree, category, trail: categoryTrail(tree, id), page };
}

function lastPage(category: PublicCategory): number {
  return Math.min(CATEGORY_MAX_PAGE, Math.max(1, Math.ceil(category.count / CATEGORY_PAGE_SIZE)));
}

/** «Инженерная доска — купить, цены и фото в каталоге Благоустрой». */
function titleOf(category: PublicCategory, page: number): string {
  const base = `${category.name} — купить, цены и фото в каталоге Благоустрой`;
  return page > 1 ? `${base}, страница ${page}` : base;
}

/**
 * Описание раздела. У страниц листинга дальше первой оно своё — с номером
 * страницы: одинаковое описание на восьми адресах поисковик читает как
 * дубль, а не как продолжение списка.
 */
function describe(
  tree: CategoryTree,
  category: PublicCategory,
  page = 1,
  facts: CategoryFacts | null = null,
): string {
  const children = category.children
    .slice(0, 4)
    .map((id) => tree.byId.get(id)?.name.toLowerCase())
    .filter(Boolean);
  const what = children.length ? `: ${children.join(", ")}` : "";
  // Цена в описании — то, что человек ищет в выдаче: «диваны от 34 200 ₽».
  const price = facts?.price ? `, цены ${priceRange(facts.price, priceOf)}` : "";
  const base = `${category.name} — ${productCount(category.count)} от магазинов и производителей${price}${what}.`;
  if (page > 1) return `Страница ${page}. ${base} Цены, фото и характеристики.`;
  const more = price ? "Фото и характеристики" : "Цены, фото и характеристики";
  return `${base} ${more}, примерка в интерьере в приложении «Благоустрой».`;
}

export async function generateMetadata(props: Props): Promise<Metadata> {
  const { tree, category, page } = await resolve(props);
  const path = pageHref(category, page);
  const facts = await loadCategoryFacts(category.id, category.children.length > 0);
  const description = describe(tree, category, page, facts);
  return {
    title: { absolute: titleOf(category, page) },
    description,
    alternates: { canonical: path },
    robots: { index: true, follow: true, "max-image-preview": "large", "max-snippet": -1 },
    openGraph: {
      type: "website",
      siteName: "Благоустрой",
      locale: "ru_RU",
      title: category.name,
      description,
      url: path,
      images: category.thumbnail ? [{ url: category.thumbnail, alt: category.name }] : [OG_BANNER],
    },
    twitter: { card: "summary_large_image" },
  };
}

function itemListSchema(items: CategoryProduct[], offset: number) {
  return {
    "@context": "https://schema.org",
    "@type": "ItemList",
    itemListElement: items.map((item, index) => ({
      "@type": "ListItem",
      position: offset + index + 1,
      url: `${SITE_ORIGIN}${item.path}`,
      name: item.name,
    })),
  };
}

export default async function CategoryPage(props: Props) {
  const { tree, category, trail, page } = await resolve(props);
  const [listing, facts] = await Promise.all([
    loadCategoryProducts(category.id, page),
    // Вводный абзац только на первой странице: на остальных он был бы дублем.
    page === 1
      ? loadCategoryFacts(category.id, category.children.length > 0)
      : Promise.resolve(null),
  ]);
  if (!listing) throw new Error(`Typesense не отдал товары категории ${category.id}`);
  const pages = Math.min(lastPage(category), Math.max(1, Math.ceil(listing.found / CATEGORY_PAGE_SIZE)));
  // Пустая страница за концом списка (товары ушли с витрины между обходами).
  if (page > 1 && listing.items.length === 0) notFound();

  const children = category.children
    .map((id) => tree.byId.get(id))
    .filter((child): child is PublicCategory => Boolean(child));
  const parents = trail.slice(0, -1);
  const intro = facts
    ? categoryIntro(
        category.name,
        category.count,
        facts,
        children.map((child) => child.name),
        priceOf,
      )
    : "";

  return (
    <PublicFrame
      trail={[
        { name: "Каталог", href: "/catalog" },
        ...parents.map((parent) => ({ name: parent.name, href: parent.path })),
        category.name,
      ]}
    >
      <JsonLd
        data={breadcrumbs([
          ["Каталог", "/catalog"],
          ...trail.map((item): [string, string] => [item.name, item.path]),
        ])}
      />
      <JsonLd data={itemListSchema(listing.items, (page - 1) * CATEGORY_PAGE_SIZE)} />

      <header className="mb-6 flex flex-col gap-2 md:mb-8">
        <h1 className="text-[26px] font-bold leading-[1.2] tracking-[-0.02em] md:text-[34px]">
          {category.name}
        </h1>
        <p className="text-sm text-neutral-text-secondary">
          {productCount(category.count)}
          {page > 1 ? ` · страница ${page} из ${pages}` : ""}
        </p>
        {intro ? (
          <p className="max-w-[820px] text-base leading-[1.6] text-neutral-text-secondary [text-wrap:pretty]">
            {intro}
          </p>
        ) : null}
      </header>

      {children.length ? (
        <nav aria-label="Подкатегории" className="mb-8">
          <ul className="flex flex-wrap gap-2">
            {children.map((child) => (
              <li key={child.id}>
                <Link
                  href={child.path}
                  className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-neutral-border bg-white px-4 text-sm font-bold transition-colors duration-fast ease-out hover:border-primary"
                >
                  {child.name}
                  <span className="font-normal text-neutral-text-secondary">{child.count}</span>
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      ) : null}

      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:gap-4 lg:grid-cols-4">
        {listing.items.map((item, index) => (
          <li key={item.id}>
            <ProductTile item={item} index={index} />
          </li>
        ))}
      </ul>

      {pages > 1 ? <Pagination category={category} page={page} pages={pages} /> : null}

      <section className="mt-12 rounded-2xl border border-neutral-border bg-white p-5 md:p-7">
        <h2 className="mb-2 text-lg font-bold">{category.name} в приложении «Благоустрой»</h2>
        <p className="text-base leading-[1.6] text-neutral-text-secondary">
          Товары от магазинов и производителей вашего города: цены, наличие и характеристики. В
          приложении товар можно примерить на фото своей комнаты, посчитать количество
          калькулятором и связаться с продавцом напрямую.
        </p>
      </section>
    </PublicFrame>
  );
}

/** Плитки первого экрана: их картинки не ждут прокрутки (первая — LCP). */
const EAGER_TILES = 4;

/** Цена числом для текста: тот же формат, что на плитках. */
function priceOf(value: number): string {
  return formatPrice(value) ?? `${value} ₽`;
}

function ProductTile({ item, index }: { item: CategoryProduct; index: number }) {
  const price = item.price !== null ? formatPrice(item.price) : null;
  return (
    <Link
      href={item.path}
      className="flex h-full flex-col overflow-hidden rounded-2xl border border-neutral-border bg-white transition-colors duration-fast ease-out hover:border-primary"
    >
      <span className="block aspect-square w-full bg-[#eef0f2]">
        {item.image ? (
          <img
            src={item.image}
            alt={item.name}
            // Размеры заранее: миниатюры квадратные 512×512, и сетка не
            // прыгает, пока они грузятся.
            width={512}
            height={512}
            loading={index < EAGER_TILES ? "eager" : "lazy"}
            fetchPriority={index === 0 ? "high" : "auto"}
            className="size-full object-contain"
          />
        ) : null}
      </span>
      <span className="flex flex-1 flex-col gap-1.5 p-3 md:p-4">
        <span className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
          <span className="text-base font-bold md:text-lg">{price ?? "Цена по запросу"}</span>
          <PriceOffer
            size="tile"
            price={item.price}
            oldPrice={item.oldPrice}
            hasOwnSale={item.hasOwnSale}
          />
        </span>
        <span className="line-clamp-3 text-[13px] font-bold leading-snug md:text-sm">
          {item.name}
        </span>
        {item.company ? (
          <span className="mt-auto truncate pt-1 text-xs text-neutral-text-secondary">
            {item.company}
          </span>
        ) : null}
        {!item.inStock ? (
          <span className="text-xs font-bold text-neutral-text-secondary">Нет в наличии</span>
        ) : null}
      </span>
    </Link>
  );
}

/** Номера страниц: первая, последняя и соседи текущей. Ссылки, а не кнопки. */
function Pagination({
  category,
  page,
  pages,
}: {
  category: PublicCategory;
  page: number;
  pages: number;
}) {
  const shown = [...new Set([1, page - 2, page - 1, page, page + 1, page + 2, pages])]
    .filter((n) => n >= 1 && n <= pages)
    .sort((a, b) => a - b);
  const base =
    "inline-flex min-h-11 min-w-11 items-center justify-center rounded-xl border px-3 text-sm font-bold";
  return (
    <nav aria-label="Страницы" className="mt-8 flex flex-wrap items-center gap-2">
      {page > 1 ? (
        <Link href={pageHref(category, page - 1)} rel="prev" className={`${base} border-neutral-border bg-white hover:border-primary`}>
          ← Назад
        </Link>
      ) : null}
      {shown.map((n, index) => (
        <span key={n} className="contents">
          {index > 0 && n - shown[index - 1] > 1 ? (
            <span className="px-1 text-neutral-text-secondary">…</span>
          ) : null}
          {n === page ? (
            <span aria-current="page" className={`${base} border-primary bg-primary/5 text-primary`}>
              {n}
            </span>
          ) : (
            <Link href={pageHref(category, n)} className={`${base} border-neutral-border bg-white hover:border-primary`}>
              {n}
            </Link>
          )}
        </span>
      ))}
      {page < pages ? (
        <Link href={pageHref(category, page + 1)} rel="next" className={`${base} border-neutral-border bg-white hover:border-primary`}>
          Дальше →
        </Link>
      ) : null}
    </nav>
  );
}
