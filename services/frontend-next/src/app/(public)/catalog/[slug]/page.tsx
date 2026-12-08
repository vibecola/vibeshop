/* eslint-disable @next/next/no-img-element */
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";

import { Gallery } from "@/components/expert-catalog/Gallery";
import { Icon, type IconName } from "@/components/icons";
import { JsonLd } from "@/components/JsonLd";
import { installHref } from "@/lib/appstore";
import { blockHtml } from "@/lib/article-html";
import { SITE_ORIGIN } from "@/lib/env";
import {
  categoryTrail,
  loadCategoryTree,
  loadNeighbours,
  type CategoryProduct,
  type PublicCategory,
} from "@/lib/public-categories";
import {
  loadCategoryTrail,
  loadPublicProduct,
  type ProductAttribute,
  type ProductStock,
  type PublicProduct,
  type VariantAxis,
  type VariantCard,
} from "@/lib/public-products";
import {
  brandOrCountry,
  productMetaDescription,
  productSchemaDescription,
  productTitle,
  type ProductSeoInput,
} from "@/lib/product-seo";
import { idFromSegment, productPath } from "@/lib/public-url";
import { breadcrumbs } from "@/lib/schema";
import { OG_BANNER } from "@/lib/seo";
import { formatPrice } from "@/lib/shortlinks";
import { PriceOffer } from "@/components/product/PriceOffer";

import { PublicFrame, type TrailItem } from "../../components/PublicFrame";

/**
 * Публичный товар: `/catalog/{слова}-{id}`.
 *
 * Страница серверная целиком. Браузерная у неё только галерея: снимки листают
 * пальцем, и её рисует тот же `Gallery`, что карточку товара в каталоге
 * специалиста.
 *
 * **Живёт в кэше пять минут.** Счётчиков карточка товара не трогает, так что кэш
 * здесь ради скорости: карточка, путь категорий и соседи — это четыре-пять
 * запросов к api-server. Цена — новая цена и остаток доходят до страницы с
 * задержкой до пяти минут.
 *
 * **Адрес сверяется с названием**, как у статьи: номер ищет товар, слова только
 * подпись, и адрес со старыми словами получает 308. Название переписывает каждый
 * импорт фида, так что без этого ссылки ломались бы на каждой выгрузке.
 *
 * **Варианты — ссылки на соседние товары**, а не переключатель на странице: у
 * каждого варианта своя цена, остаток и своя страница в индексе. Как выбирается
 * сосед и когда оси не различают товары — `lib/public-products.ts`.
 */

// Литерал, а не константа из модуля: Next читает его статически.
export const revalidate = 300;

type Props = { params: Promise<{ slug: string }> };

async function resolveProduct(params: Props["params"]): Promise<PublicProduct> {
  const { slug } = await params;
  const id = idFromSegment(slug);
  if (id === null) notFound();

  const loaded = await loadPublicProduct(id);
  if (loaded.state === "missing") notFound();
  // «Не знаем» — это 5xx, а не 404, по той же причине, что у статьи.
  if (loaded.state === "unavailable") {
    throw new Error(`api-server не отдал товар ${id}: ${loaded.reason}`);
  }

  const canonical = productPath(loaded.product.id, loaded.product.name);
  if (`/catalog/${slug}` !== canonical) permanentRedirect(canonical);
  return loaded.product;
}

function priceText(product: PublicProduct): string {
  return (product.price !== null ? formatPrice(product.price) : null) ?? "Цена по запросу";
}

/** Товар глазами `lib/product-seo.ts`: заголовок, описание, разметка. */
function seoInput(product: PublicProduct): ProductSeoInput {
  return {
    name: product.name,
    sku: product.sku,
    priceText: product.price !== null ? formatPrice(product.price) : null,
    stock: product.stock,
    description: product.description,
    aboutProduct: product.aboutProduct,
    attributes: product.attributes,
    axes: product.axes,
    companyName: product.company.name,
  };
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const product = await resolveProduct(params);
  const path = productPath(product.id, product.name);
  const description = productMetaDescription(seoInput(product));
  const photo = product.photos[0];

  return {
    title: { absolute: productTitle(seoInput(product)) },
    description,
    alternates: { canonical: path },
    robots: { index: true, follow: true, "max-image-preview": "large", "max-snippet": -1 },
    openGraph: {
      type: "website",
      siteName: "Благоустрой",
      locale: "ru_RU",
      title: product.name,
      description,
      url: path,
      images: photo ? [{ url: photo.url, alt: product.name }] : [OG_BANNER],
    },
    twitter: { card: "summary_large_image" },
  };
}

const AVAILABILITY: Record<ProductStock, string> = {
  in_stock: "https://schema.org/InStock",
  // «Под заказ» — сделают или привезут, а не «ещё не вышел»: это BackOrder.
  on_order: "https://schema.org/BackOrder",
  out_of_stock: "https://schema.org/OutOfStock",
};

function productSchema(product: PublicProduct, url: string) {
  const description = productSchemaDescription(seoInput(product));
  const { brand, country } = brandOrCountry(product.brand);
  return {
    "@context": "https://schema.org",
    "@type": "Product",
    "@id": `${url}#product`,
    url,
    name: product.name,
    ...(description ? { description } : {}),
    ...(product.sku ? { sku: product.sku } : {}),
    ...(brand ? { brand: { "@type": "Brand", name: brand } } : {}),
    ...(country ? { countryOfOrigin: { "@type": "Country", name: country } } : {}),
    ...(product.photos.length ? { image: product.photos.slice(0, 10).map((p) => p.url) } : {}),
    // Предложение без цены поисковики считают ошибкой разметки: у товара «цена
    // по запросу» его нет вовсе.
    ...(product.price !== null
      ? {
          offers: {
            "@type": "Offer",
            url,
            priceCurrency: "RUB",
            price: product.price.toFixed(2),
            availability: AVAILABILITY[product.stock],
            itemCondition: "https://schema.org/NewCondition",
            ...(product.company.name
              ? { seller: { "@type": "Organization", name: product.company.name } }
              : {}),
          },
        }
      : {}),
  };
}

export default async function ProductPage({ params }: Props) {
  const product = await resolveProduct(params);
  const path = productPath(product.id, product.name);
  const url = `${SITE_ORIGIN}${path}`;
  // Путь категорий берётся из дерева каталога: там у каждой категории есть
  // своя страница, и крошки становятся ссылками. Поиск не ответил — старый
  // путь названиями через api-server: крошки без ссылок лучше, чем без крошек.
  const tree = await loadCategoryTree();
  const chain = tree ? categoryTrail(tree, product.categoryId) : [];
  const categories: TrailItem[] = chain.length
    ? chain.map((category) => ({ name: category.name, href: category.path }))
    : await loadCategoryTrail(product.categoryId);
  const leaf = chain.at(-1) ?? null;
  const neighbours = leaf ? await loadNeighbours(leaf, product.id) : [];
  // Страна в поле бренда («Бренд: Беларусь») подписывается как страна.
  const { brand, country } = brandOrCountry(product.brand);
  const meta = [
    product.sku ? `Артикул ${product.sku}` : "",
    brand ? `Бренд: ${brand}` : "",
    country ? `Страна: ${country}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <PublicFrame trail={[{ name: "Каталог", href: "/catalog" }, ...categories, product.name]}>
      <JsonLd data={productSchema(product, url)} />
      <JsonLd
        data={breadcrumbs([
          ["Каталог", "/catalog"],
          ...chain.map((category): [string, string] => [category.name, category.path]),
          [product.name, path],
        ])}
      />

      <div className="grid items-start gap-6 md:grid-cols-2 md:gap-10 lg:grid-cols-[minmax(0,620px)_minmax(0,1fr)] lg:gap-12">
        <div className="md:sticky md:top-24">
          <Gallery photos={product.photos} alt={product.name} />
        </div>

        <div className="flex min-w-0 flex-col gap-5">
          <div className="flex flex-col gap-2">
            <h1 className="text-2xl font-bold leading-[1.25] tracking-[-0.02em] [text-wrap:pretty] md:text-[30px] md:leading-[1.2]">
              {product.name}
            </h1>
            {meta ? <p className="text-sm text-neutral-text-secondary">{meta}</p> : null}
          </div>

          <PriceCard product={product} />

          {product.axes.map((axis) => (
            <AxisPicker key={axis.name} axis={axis} />
          ))}
          {product.ambiguous ? <VariantList variants={product.variants} /> : null}

          <Actions product={product} />
          {product.company.name ? <SellerCard product={product} /> : null}
        </div>
      </div>

      <Details product={product} />
      {leaf && neighbours.length ? <Neighbours category={leaf} items={neighbours} /> : null}
    </PublicFrame>
  );
}

/**
 * «Ещё в разделе»: соседи по категории и ссылка на сам раздел. Блок держит
 * связность каталога — до него карточка ссылалась только на свои варианты, и
 * большая часть товаров была достижима лишь из sitemap.
 */
function Neighbours({ category, items }: { category: PublicCategory; items: CategoryProduct[] }) {
  return (
    <section className="mt-10 md:mt-12">
      <div className="mb-4 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 className="text-xl font-bold tracking-[-0.01em] md:text-[22px]">
          Ещё в разделе «{category.name}»
        </h2>
        <Link href={category.path} className="text-sm font-bold text-primary">
          Все товары раздела
        </Link>
      </div>
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4 md:gap-4">
        {items.map((item) => (
          <li key={item.id}>
            <Link
              href={item.path}
              className="flex h-full flex-col overflow-hidden rounded-2xl border border-neutral-border bg-white transition-colors duration-fast ease-out hover:border-primary"
            >
              <span className="block aspect-square w-full bg-[#eef0f2]">
                {item.image ? (
                  <img src={item.image} alt="" loading="lazy" className="size-full object-contain" />
                ) : null}
              </span>
              <span className="flex flex-1 flex-col gap-1 p-3">
                <span className="text-[15px] font-bold">
                  {(item.price !== null ? formatPrice(item.price) : null) ?? "Цена по запросу"}
                </span>
                <span className="line-clamp-2 text-[13px] font-bold leading-snug">{item.name}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * «за м²». Единица штук не пишется: «Цена за штуку» рядом с ценой дивана
 * сообщает очевидное, а из фидов она приходит и как «шт», и как «Штука».
 */
function unitLabel(unit: string): string | null {
  const value = unit.trim();
  if (!value || /^шт/i.test(value)) return null;
  return value.toLowerCase();
}

const STOCK: Record<ProductStock, { label: string; dot: string; text: string }> = {
  in_stock: { label: "В наличии", dot: "bg-primary", text: "text-primary" },
  on_order: { label: "Под заказ", dot: "bg-quality-fair", text: "text-[#a16207]" },
  out_of_stock: {
    label: "Нет в наличии",
    dot: "bg-[#9aa4b0]",
    text: "text-neutral-text-secondary",
  },
};

function PriceCard({ product }: { product: PublicProduct }) {
  const unit = product.price !== null ? unitLabel(product.unit) : null;
  const stock = STOCK[product.stock];
  return (
    <div className="flex flex-col gap-2.5 rounded-[14px] border border-neutral-border bg-white px-5 py-4">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-[28px] font-bold leading-none tracking-[-0.02em] md:text-[34px]">
          {priceText(product)}
        </span>
        <PriceOffer
          size="page"
          price={product.price}
          oldPrice={product.oldPrice}
        />
      </div>
      {unit ? <p className="text-sm text-neutral-text-secondary">Цена за {unit}</p> : null}
      <p className={`flex items-center gap-2 text-sm font-bold ${stock.text}`}>
        <span className={`size-2 rounded-full ${stock.dot}`} />
        {stock.label}
      </p>
    </div>
  );
}

function AxisPicker({ axis }: { axis: VariantAxis }) {
  return (
    <div className="flex flex-col gap-2.5">
      <p className="text-sm">
        <span className="text-neutral-text-secondary">{axis.name}: </span>
        <span className="font-bold">{axis.current ?? "не указано"}</span>
      </p>
      <div className="flex flex-wrap gap-2.5">
        {axis.options.map((option) =>
          axis.color && option.colorHex ? (
            <Swatch key={option.value} value={option.value} colorHex={option.colorHex} current={option.current} path={option.path} />
          ) : (
            <Chip key={option.value} value={option.value} current={option.current} path={option.path} />
          ),
        )}
      </div>
    </div>
  );
}

function Chip({ value, current, path }: { value: string; current: boolean; path: string | null }) {
  if (current) {
    return (
      <span
        aria-current="true"
        className="inline-flex min-h-11 items-center rounded-xl border-2 border-primary bg-primary/5 px-4 text-sm font-bold text-primary"
      >
        {value}
      </span>
    );
  }
  if (!path) return null;
  return (
    <Link
      href={path}
      className="inline-flex min-h-11 items-center rounded-xl border border-neutral-border bg-white px-4 text-sm font-bold transition-colors duration-fast ease-out hover:border-primary"
    >
      {value}
    </Link>
  );
}

/** Кружок цвета. Название цвета в подсказке и для голоса: цвет один не говорит. */
function Swatch({
  value,
  colorHex,
  current,
  path,
}: {
  value: string;
  colorHex: string;
  current: boolean;
  path: string | null;
}) {
  const inner = (
    <span
      className="block size-full rounded-full border border-black/10"
      style={{ background: colorHex }}
    />
  );
  if (current) {
    return (
      <span
        aria-current="true"
        aria-label={value}
        title={value}
        className="flex size-11 rounded-full border-2 border-primary p-[3px]"
      >
        {inner}
      </span>
    );
  }
  if (!path) return null;
  return (
    <Link
      href={path}
      aria-label={value}
      title={value}
      className="flex size-11 rounded-full border-2 border-neutral-border p-[3px] transition-colors duration-fast ease-out hover:border-primary"
    >
      {inner}
    </Link>
  );
}

const VARIANTS_SHOWN = 6;

/**
 * Соседи списком: когда оси не различают товары группы, до части из них иначе
 * не добраться.
 */
function VariantList({ variants }: { variants: VariantCard[] }) {
  const card = (variant: VariantCard) => (
    <li key={variant.id}>
      <Link
        href={variant.path}
        className="flex items-center gap-3 rounded-xl border border-neutral-border bg-white p-2 transition-colors duration-fast ease-out hover:border-primary"
      >
        <span className="block size-12 shrink-0 overflow-hidden rounded-lg bg-[#eef0f2]">
          {variant.image ? (
            <img src={variant.image} alt="" loading="lazy" className="size-full object-contain" />
          ) : null}
        </span>
        <span className="line-clamp-2 min-w-0 text-[13px] font-bold leading-snug">
          {variant.name}
        </span>
      </Link>
    </li>
  );
  const shown = variants.slice(0, VARIANTS_SHOWN);
  const rest = variants.slice(VARIANTS_SHOWN);

  return (
    <div className="flex flex-col gap-2.5">
      <p className="text-sm font-bold">Другие варианты</p>
      <ul className="grid gap-2 sm:grid-cols-2">{shown.map(card)}</ul>
      {rest.length ? (
        <details>
          <summary className="min-h-11 cursor-pointer py-2.5 text-sm font-bold text-primary">
            Показать ещё {rest.length}
          </summary>
          <ul className="grid gap-2 sm:grid-cols-2">{rest.map(card)}</ul>
        </details>
      ) : null}
    </div>
  );
}

/**
 * Что можно сделать с товаром.
 *
 * Главное действие одно и ведёт в магазин приложений (`installHref`): заказать
 * на сайте нельзя, а короткая ссылка своего домена приложение не открывает. Звонок
 * — второе действие и только если у компании есть номер.
 */
function Actions({ product }: { product: PublicProduct }) {
  const phone = product.company.phone;
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap gap-3">
        <a
          href={installHref("product_card")}
          className="flex h-14 flex-1 items-center justify-center gap-2.5 whitespace-nowrap rounded-[14px] bg-primary px-7 text-base font-bold text-white shadow-[0_6px_20px_rgba(29,122,79,0.32)] transition-colors duration-fast ease-out hover:bg-primary-dark"
        >
          <Icon name="download" className="text-[22px]" />
          Скачать приложение
        </a>
        {phone ? (
          <a
            href={`tel:${phone.tel}`}
            aria-label={`Позвонить: ${phone.display}`}
            className="flex h-14 items-center justify-center gap-2 whitespace-nowrap rounded-[14px] border border-neutral-border bg-white px-6 text-base font-bold transition-colors duration-fast ease-out hover:border-primary"
          >
            <Icon name="call" className="text-xl text-primary" />
            Позвонить
          </a>
        ) : null}
      </div>
      <p className="text-sm leading-normal text-neutral-text-secondary">
        В приложении товар можно примерить на фото своей комнаты. Заказ и оплата напрямую у
        компании.
      </p>
    </div>
  );
}

function SellerCard({ product }: { product: PublicProduct }) {
  const { company } = product;
  return (
    <div className="flex items-center gap-3.5 rounded-[14px] border border-neutral-border bg-white p-4">
      {company.logo ? (
        <img
          src={company.logo}
          alt=""
          className="size-12 shrink-0 rounded-xl border border-neutral-border bg-white object-contain"
        />
      ) : (
        <span className="flex size-12 shrink-0 items-center justify-center rounded-xl bg-[#eceef1] text-neutral-text-secondary">
          <Icon name="storefront" className="text-2xl" />
        </span>
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <p className="truncate text-base font-bold">{company.name}</p>
        {company.address ? (
          <p className="flex min-w-0 items-center gap-1 text-[13px] text-neutral-text-secondary">
            <Icon name="location_on" className="shrink-0 text-base" />
            <span className="truncate">{company.address}</span>
          </p>
        ) : null}
      </div>
      {company.id !== null ? (
        <Link
          href={`/c/${company.id}`}
          className="shrink-0 whitespace-nowrap text-sm font-bold text-primary"
        >
          Все товары
        </Link>
      ) : null}
    </div>
  );
}

const CARD = "rounded-2xl border border-neutral-border bg-white p-5 md:p-7";
const CARD_TITLE = "mb-3 text-xl font-bold tracking-[-0.01em] md:text-[22px]";

const INFO_COLUMNS = ["", "", "md:grid-cols-2", "md:grid-cols-3"];

/**
 * Описание и характеристики.
 *
 * Форматов описания два. Новый — поля «О товаре», «Комплектация», «Гарантия» и
 * «Дополнительно», их компания пишет в кабинете текстом. Старый — одно поле
 * `description`, чаще всего HTML из фида: он проходит через белый список тегов
 * (`blockHtml`). Есть оба — показываются оба. Пустое поле не рисуется.
 */
function Details({ product }: { product: PublicProduct }) {
  const allInfos: { title: string; text: string; icon: IconName }[] = [
    { title: "Комплектация", text: product.equipment, icon: "inventory_2" },
    { title: "Гарантия", text: product.warranty, icon: "task_alt" },
    { title: "Дополнительно", text: product.extraInfo, icon: "info" },
  ];
  const infos = allInfos.filter((info) => info.text);
  const hasText = Boolean(product.aboutProduct || product.description || infos.length);
  const hasSpecs = product.attributes.length > 0;
  if (!hasText && !hasSpecs) return null;

  return (
    <div
      className={`mt-10 grid items-start gap-6 md:mt-12 ${
        hasText && hasSpecs ? "lg:grid-cols-[minmax(0,1fr)_420px] lg:gap-8" : ""
      }`}
    >
      {hasText ? (
        <div className="flex min-w-0 flex-col gap-5">
          {product.aboutProduct ? (
            <section className={CARD}>
              <h2 className={CARD_TITLE}>О товаре</h2>
              <p className="whitespace-pre-line text-base leading-[1.6] [text-wrap:pretty]">
                {product.aboutProduct}
              </p>
            </section>
          ) : null}
          {product.description ? (
            <section className={CARD}>
              <h2 className={CARD_TITLE}>Описание</h2>
              <div
                className="rich-description public-prose text-base leading-[1.6] [overflow-wrap:anywhere]"
                dangerouslySetInnerHTML={{ __html: blockHtml(product.description) }}
              />
            </section>
          ) : null}
          {infos.length ? (
            <div className={`grid gap-4 ${INFO_COLUMNS[infos.length]}`}>
              {infos.map((info) => (
                <section
                  key={info.title}
                  className="flex gap-3 rounded-2xl border border-neutral-border bg-white p-4 md:flex-col md:p-5"
                >
                  <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                    <Icon name={info.icon} className="text-[22px]" />
                  </span>
                  <div className="flex min-w-0 flex-col gap-1">
                    <h3 className="text-[15px] font-bold">{info.title}</h3>
                    <p className="whitespace-pre-line text-sm leading-[1.55] text-neutral-text-secondary">
                      {info.text}
                    </p>
                  </div>
                </section>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {hasSpecs ? <Specs attributes={product.attributes} /> : null}
    </div>
  );
}

const SPECS_SHOWN = 12;

/**
 * Характеристики. У товаров из фида их бывает по сорок, и таблица в три экрана
 * отодвинула бы всё остальное: первые двенадцать видны, остальные раскрываются.
 */
function Specs({ attributes }: { attributes: ProductAttribute[] }) {
  // Несколько значений фид склеивает через «;». Через запятую их читают.
  const row = (attr: ProductAttribute, key: number) => (
    <div key={key} className="flex gap-4 border-t border-[#f0f2f4] py-2.5">
      <dt className="w-[42%] shrink-0 text-sm text-neutral-text-secondary">{attr.name}</dt>
      <dd className="min-w-0 flex-1 text-sm font-bold [overflow-wrap:anywhere]">
        {attr.value
          .split(";")
          .map((part) => part.trim())
          .filter(Boolean)
          .join(", ")}
      </dd>
    </div>
  );
  const shown = attributes.slice(0, SPECS_SHOWN);
  const rest = attributes.slice(SPECS_SHOWN);

  return (
    <section className="rounded-2xl border border-neutral-border bg-white px-5 pb-2 pt-5 md:px-6">
      <h2 className="mb-3 text-lg font-bold">Характеристики</h2>
      <dl>{shown.map((attr, index) => row(attr, index))}</dl>
      {rest.length ? (
        <details>
          <summary className="min-h-11 cursor-pointer border-t border-[#f0f2f4] py-3 text-sm font-bold text-primary">
            Все характеристики ({attributes.length})
          </summary>
          <dl>{rest.map((attr, index) => row(attr, SPECS_SHOWN + index))}</dl>
        </details>
      ) : null}
    </section>
  );
}
