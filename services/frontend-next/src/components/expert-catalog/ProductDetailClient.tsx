"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";

import { useMainScrolled } from "@/components/cabinet/useMainScrolled";
import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import {
  checkFavorite,
  fetchCatalogProduct,
  fetchCategoryName,
  type CatalogProduct,
} from "@/lib/expert-catalog";
import { formatPrice } from "@/lib/products";
import { PriceOffer } from "@/components/product/PriceOffer";

import { FavoriteButton } from "./FavoriteButton";
import { Gallery } from "./Gallery";
import { EmptyState } from "./states";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Карточка товара в каталоге специалиста — порт `static/js/product-detail.js`.
 *
 * Экран только смотрит: править чужой товар специалисту нечем, единственное
 * действие здесь — отметка избранного.
 *
 * Что исправлено против оригинала, и это не переделка, а починка.
 *
 * **Характеристики показываются.** Оригинал читал `product.search_attributes`,
 * а карточка товара из api-server отдаёт `attributes` списком пар — поля с
 * таким именем в ответе нет вовсе, и блок характеристик был пуст у любого
 * товара. Разбор переехал в `fetchCatalogProduct`.
 *
 * **Категория показывается.** Она бралась из `product.category_name`, которого
 * в ответе тоже нет: ручка отдаёт `category_id`. Имя приезжает отдельным
 * необязательным запросом — не ответил, значит бейджа нет.
 *
 * **Плашки «Не активен» больше нет.** Ручка публичная и неопубликованный товар
 * не отдаёт вовсе, значит показать эту плашку было нечему: код проверял
 * `is_published === false` на ответе, где такого товара быть не может.
 *
 * **404 отличается от обрыва связи.** Оригинал на любую беду рисовал «проверьте
 * соединение и попробуйте снова», то есть звал нажимать «Повторить» на товар,
 * который снят с продажи. Теперь это разные экраны, и с первого ведёт ссылка
 * обратно в каталог.
 *
 * Телефон. Кнопка избранного стоит в липкой полосе у нижнего края, а не в
 * середине страницы: карточка длиной в три экрана, и единственное действие,
 * уехавшее вверх с первым движением пальца, — это действие, которого нет.
 * Полоса `sticky`, а не `fixed`, и **без своего отступа под нижнюю панель**:
 * `<main>` кабинета уже укорочен на её высоту. Кнопка при этом одна на оба
 * случая — дерево разводит `usePhone`, а не вторая копия под `md:hidden`.
 */

type ViewState = "loading" | "ok" | "not-found" | "error";

export function ProductDetailClient({ productId }: { productId: number }) {
  const phone = usePhone();
  const scrolled = useMainScrolled();
  const [product, setProduct] = useState<CatalogProduct | null>(null);
  const [category, setCategory] = useState("");
  const [favorite, setFavorite] = useState(false);
  const [view, setView] = useState<ViewState>("loading");
  const [attempt, setAttempt] = useState(0);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const [titleGone, setTitleGone] = useState(false);

  useEffect(() => {
    let alive = true;
    setView("loading");

    // Отметка избранного едет рядом с товаром, а не после него: оба запроса
    // независимы, и вторым кругом карточка ждала бы вдвое дольше.
    checkFavorite(productId).then((value) => {
      if (alive) setFavorite(value);
    });

    fetchCatalogProduct(productId).then((result) => {
      if (!alive) return;
      if (result.status !== "ok") {
        setView(result.status === "not_found" ? "not-found" : "error");
        return;
      }
      setProduct(result.product);
      setView("ok");
      if (result.product.categoryId != null) {
        fetchCategoryName(result.product.categoryId).then((name) => {
          if (alive) setCategory(name);
        });
      }
    });

    return () => {
      alive = false;
    };
  }, [productId, attempt]);

  // Заголовок страницы во вкладке — как в оригинале: по названию товара
  // отличают одну открытую карточку от другой.
  useEffect(() => {
    if (!product) return;
    const previous = document.title;
    document.title = `${product.name} — Каталог`;
    return () => {
      document.title = previous;
    };
  }, [product]);

  /**
   * Уехал ли заголовок под липкую полосу.
   *
   * Порогом служит сам заголовок, а не число пикселей: его высота записана в
   * классах, и повторить её здесь значило бы держать одну высоту в двух местах.
   */
  useEffect(() => {
    const title = titleRef.current;
    if (!title) return;
    const seen = { value: false };
    const observer = new IntersectionObserver(
      ([entry]) => {
        // Первое срабатывание сообщает о текущем положении. Пока заголовок ни
        // разу не был виден, «не виден» значит «страница ещё не разложилась».
        if (entry.isIntersecting) seen.value = true;
        setTitleGone(seen.value && !entry.isIntersecting);
      },
      { root: document.querySelector("main"), threshold: 0 },
    );
    observer.observe(title);
    return () => observer.disconnect();
  }, [product]);

  const favoriteButton = product ? (
    <FavoriteButton
      productId={product.id}
      active={favorite}
      onChange={setFavorite}
      variant="wide"
    />
  ) : null;

  return (
    <PageColumn bleed topBar gap={false}>
      {/* Полоса одна на оба состояния: пока страница не прокручена, это ссылка
          «В каталог»; уехал заголовок — она же липнет к верху, получает фон и
          забирает в себя название товара. Полоса обязана быть прямым ребёнком
          колонки страницы: `sticky` не выходит за пределы родителя. */}
      <div
        className={`sticky top-0 z-20 flex items-center gap-1.5 border-b px-4 py-2 backdrop-blur transition-colors duration-base ease-out md:px-0 ${
          scrolled
            ? "border-gray-200 bg-background-light/90"
            : "border-transparent bg-background-light/0"
        }`}
      >
        <Link
          href="/expert/catalog"
          className="-ml-2 flex h-11 shrink-0 items-center gap-1.5 rounded-[10px] px-2 text-sm font-bold text-neutral-text-secondary transition-colors hover:text-primary"
        >
          <Icon name="arrow_back" className="text-xl" />
          <span className={titleGone ? "sr-only" : ""}>В каталог</span>
        </Link>
        <span
          className={`min-w-0 flex-1 truncate text-[15px] font-bold tracking-[-0.01em] text-neutral-text transition-opacity duration-base ease-out ${
            titleGone ? "opacity-100" : "pointer-events-none opacity-0"
          }`}
          aria-hidden={!titleGone}
        >
          {product?.name ?? ""}
        </span>
      </div>

      {view === "loading" ? <DetailSkeleton /> : null}

      {view === "not-found" ? (
        <EmptyState
          icon="search_off"
          title="Товар не найден"
          text="Его сняли с продажи или он больше не публикуется. В каталоге есть похожие."
        >
          <Link
            href="/expert/catalog"
            className="mt-1 inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-primary px-5 text-[15px] font-bold text-white shadow-sm transition-[background-color,scale] duration-fast ease-settle hover:bg-primary-dark active:scale-95"
          >
            <Icon name="storefront" className="text-[22px]" />
            В каталог
          </Link>
        </EmptyState>
      ) : null}

      {view === "error" ? (
        <EmptyState
          icon="error"
          iconClass="text-red-500"
          title="Не удалось загрузить товар"
          text="Проверьте соединение и попробуйте снова."
        >
          <button
            type="button"
            onClick={() => setAttempt((n) => n + 1)}
            className="inline-flex h-12 items-center justify-center gap-2 rounded-xl px-4 text-[15px] font-bold text-primary transition-colors hover:text-primary-dark"
          >
            <Icon name="refresh" className="text-xl" />
            Повторить
          </button>
        </EmptyState>
      ) : null}

      {view === "ok" && product ? (
        <>
          <div className="grid grid-cols-1 items-start gap-5 px-4 pt-3 md:grid-cols-2 md:gap-8 md:px-0 md:pt-4">
            <Gallery photos={product.photos} alt={product.name} />

            <div className="flex flex-col gap-4">
              {category || product.brand ? (
                <div className="flex flex-wrap items-center gap-2">
                  {category ? (
                    <span className="inline-flex items-center rounded-full bg-primary/10 px-2.5 py-1 text-xs font-bold text-primary">
                      {category}
                    </span>
                  ) : null}
                  {product.brand ? (
                    <span className="inline-flex items-center rounded-full bg-[#f0f2f4] px-2.5 py-1 text-xs font-bold text-neutral-text-secondary">
                      {product.brand}
                    </span>
                  ) : null}
                </div>
              ) : null}

              <h1
                ref={titleRef}
                className="text-2xl font-bold leading-8 tracking-tight text-neutral-text md:text-3xl md:leading-9"
              >
                {product.name}
              </h1>

              {product.sku ? (
                <p className="-mt-2 text-sm text-neutral-text-secondary">
                  Артикул {product.sku}
                </p>
              ) : null}

              <PriceBlock product={product} />

              {/* На широком экране кнопка стоит здесь, на телефоне — в липкой
                  полосе внизу. Кнопка одна, место разное. */}
              {!phone ? favoriteButton : null}

              {product.attributes.length > 0 ? (
                <section className="flex flex-col gap-2">
                  <h2 className="text-xs font-bold uppercase tracking-wider text-neutral-text-secondary">
                    Характеристики
                  </h2>
                  <dl className="divide-y divide-gray-100 overflow-hidden rounded-xl border border-gray-100 bg-white">
                    {product.attributes.map((attr) => (
                      <div
                        key={`${attr.name}:${attr.value}`}
                        className="flex items-start gap-3 px-3.5 py-2.5 md:gap-4 md:px-4 md:py-3"
                      >
                        <dt className="w-[42%] shrink-0 text-[13px] leading-5 text-neutral-text-secondary md:w-44 md:text-sm">
                          {attr.name}
                        </dt>
                        <dd className="min-w-0 flex-1 text-[13px] font-medium leading-5 text-neutral-text md:text-sm">
                          {attr.value}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </section>
              ) : null}
            </div>
          </div>

          {product.description ? (
            <section className="mt-5 px-4 md:mt-8 md:px-0">
              <div className="rounded-xl border border-gray-100 bg-white p-4 md:p-6">
                <h2 className="mb-3 flex items-center gap-2 text-base font-bold text-neutral-text">
                  <Icon name="description" className="text-xl text-neutral-text-secondary" />
                  Описание
                </h2>
                {/* Описание приходит текстом, а не разметкой: переносы строк
                    сохраняет `whitespace-pre-line`, а вставлять чужой HTML в
                    страницу кабинета нечем и незачем. */}
                <p className="whitespace-pre-line text-[15px] leading-relaxed text-neutral-text-secondary">
                  {product.description}
                </p>
              </div>
            </section>
          ) : null}

          {/* Липкая полоса: `sticky`, а не `fixed`, и без своего отступа под
              нижнюю панель — область прокрутки `<main>` уже укорочена на её
              высоту. Со вторым отступом полоса зависла бы в воздухе. */}
          {phone ? (
            <div className="sticky bottom-0 z-20 mt-5 border-t border-gray-200 bg-background-light/95 px-4 py-2.5 backdrop-blur">
              {favoriteButton}
            </div>
          ) : null}
        </>
      ) : null}
    </PageColumn>
  );
}

/**
 * Цена, старая цена и скидка.
 *
 * Что зачёркивать и какой процент назвать, решает `PriceOffer`, общий с
 * плитками. Единица измерения стоит
 * отдельной строкой под ценой: «12 400 ₽ за м²» и «12 400 ₽» — это разные
 * цены, и путать их дорого.
 */
function PriceBlock({ product }: { product: CatalogProduct }) {
  return (
    <div className="rounded-xl bg-[#f0f2f4] p-4">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-[28px] font-bold leading-8 tracking-[-0.02em] text-neutral-text md:text-3xl">
          {product.price != null ? formatPrice(product.price) : "Цена не указана"}
        </span>
        <PriceOffer
          size="page"
          price={product.price}
          oldPrice={product.oldPrice}
        />
      </div>
      {product.unit ? (
        <p className="mt-1 text-sm text-neutral-text-secondary">за {product.unit}</p>
      ) : null}
    </div>
  );
}

function DetailSkeleton() {
  return (
    <div className="grid grid-cols-1 items-start gap-5 px-4 pt-3 md:grid-cols-2 md:gap-8 md:px-0 md:pt-4">
      <div className="aspect-square w-full animate-pulse rounded-2xl bg-gray-200" />
      <div className="flex flex-col gap-3">
        <div className="h-5 w-24 animate-pulse rounded-full bg-gray-200" />
        <div className="h-8 w-3/4 animate-pulse rounded-lg bg-gray-200" />
        <div className="h-20 w-full animate-pulse rounded-xl bg-gray-200" />
        <div className="h-12 w-full animate-pulse rounded-xl bg-gray-200" />
        <div className="mt-2 flex flex-col gap-2">
          {[0, 1, 2, 3].map((i) => (
            <div
              key={i}
              className="h-4 w-full animate-pulse rounded bg-gray-200"
            />
          ))}
        </div>
      </div>
    </div>
  );
}
