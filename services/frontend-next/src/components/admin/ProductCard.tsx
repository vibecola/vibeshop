"use client";

import Link from "next/link";

import { formatPrice } from "@/lib/products";
import { productEditHref, type AdminProductDoc } from "@/lib/admin-products";
import { PRODUCT_SHELF_LABEL, productShelf, type ProductShelf } from "@/lib/visibility";

/**
 * Карточка товара в админке.
 *
 * Одна на два экрана: список всех товаров (`/admin/products`) и товары
 * категории в шторке на `/admin/categories`. В Jinja это были две функции,
 * `renderProductCard` и `renderCatProductCard`, и они уже разошлись: первая
 * рисовала старую цену и метку скидки, вторая нет, а статус чернового товара
 * называла по-разному. Факты у обеих одни и те же, поэтому разница осталась
 * только в плотности: `dense` — для сетки в шторке, где колонок впятеро больше.
 *
 * На телефоне обычная карточка ужимается до плитки в две колонки, как товар в
 * кабинете компании (`app/products/ProductCard`): меньше отступы и шрифт,
 * плашки в левом верхнем углу столбиком и с обрезкой, без строки
 * «Редактировать» (вся плитка и есть ссылка в редактор). В одну колонку на
 * экран влезало полтора товара.
 *
 * Плашка говорит, видят ли товар покупатели, а не нажата ли публикация
 * (`productShelf`, NEC-412). «Опубликован» по одному `is_published` здесь уже
 * стоял, и карточка того же товара ему противоречила.
 */

const SHELF_BADGE: Record<ProductShelf, string> = {
  on_shelf: "bg-primary",
  draft: "bg-gray-500",
  hidden: "bg-amber-500",
  no_category: "bg-amber-500",
};

/** Плашка состояния. Её же ставит шторка товаров комнатной категории. */
export function ShelfBadge({ shelf, className = "" }: { shelf: ProductShelf; className?: string }) {
  return (
    <span className={`rounded-md font-semibold text-white ${SHELF_BADGE[shelf]} ${className}`}>
      {PRODUCT_SHELF_LABEL[shelf]}
    </span>
  );
}

type Props = {
  product: AdminProductDoc;
  dense?: boolean;
};

export function ProductCard({ product, dense = false }: Props) {
  const name = product.name || "Без названия";
  const href = productEditHref(product);
  const shelf = productShelf(product);
  const draft = shelf === "draft";
  const price = typeof product.price === "number" ? formatPrice(product.price) : null;
  const oldPrice =
    product.has_discount === true && typeof product.old_price === "number"
      ? formatPrice(product.old_price)
      : null;

  const cover = product.image_thumbnail ? (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={product.image_thumbnail}
      alt=""
      loading="lazy"
      className="size-full object-cover transition-transform duration-slow ease-settle group-hover:scale-105"
    />
  ) : (
    <div className="flex size-full items-center justify-center bg-[#f0f2f4]">
      <span className={`material-symbols-outlined text-gray-300 ${dense ? "text-[40px]" : "text-5xl"}`}>
        image
      </span>
    </div>
  );

  const body = (
    <>
      <div className="relative aspect-[4/3] w-full overflow-hidden bg-[#f0f2f4]">
        {cover}
        {dense ? (
          <>
            <ShelfBadge
              shelf={shelf}
              className="absolute right-2 top-2 z-10 px-2.5 py-1 text-xs shadow-sm"
            />
            {product.has_discount === true ? (
              <span className="absolute left-2 top-2 z-10 rounded-md bg-red-500 px-2.5 py-1 text-xs font-semibold text-white shadow-sm">
                Скидка
              </span>
            ) : null}
          </>
        ) : (
          // Столбиком в одном углу, а не по двум: на плитке шириной 160px
          // «Не виден покупателям» справа и «Скидка» слева наезжали друг на
          // друга.
          <span className="absolute left-1.5 top-1.5 z-10 flex max-w-[calc(100%-12px)] flex-col items-start gap-1 md:left-2 md:right-2 md:top-2 md:max-w-none md:flex-row-reverse md:justify-between">
            <ShelfBadge
              shelf={shelf}
              className="max-w-full truncate px-1.5 py-0.5 text-[11px] leading-[15px] shadow-sm md:px-2.5 md:py-1 md:text-xs"
            />
            {product.has_discount === true ? (
              <span className="rounded-md bg-red-500 px-1.5 py-0.5 text-[11px] font-semibold leading-[15px] text-white shadow-sm md:px-2.5 md:py-1 md:text-xs">
                Скидка
              </span>
            ) : null}
          </span>
        )}
      </div>

      <div
        className={`flex flex-1 flex-col ${dense ? "gap-2 p-3" : "gap-1 p-2.5 md:gap-2 md:p-4"}`}
      >
        <h3
          title={name}
          className={`line-clamp-2 break-words font-semibold leading-snug text-neutral-text ${
            dense ? "text-xs" : "text-[13px] md:text-base"
          }`}
        >
          {name}
        </h3>

        <div className="flex flex-col gap-0.5">
          {product.sku ? (
            <p className="truncate text-[11px] text-gray-400 md:text-xs">Арт: {product.sku}</p>
          ) : null}
          {product.category_name && !dense ? (
            <p className="hidden text-xs text-neutral-text-secondary md:line-clamp-1">
              {product.category_name}
            </p>
          ) : null}
          {product.company_name ? (
            <p className="line-clamp-1 text-[11px] text-neutral-text-secondary md:text-xs">
              <span className="material-symbols-outlined align-middle text-[14px]">storefront</span>{" "}
              {product.company_name}
            </p>
          ) : null}
        </div>

        {/* Цена и номер переносятся, а не сжимаются: на узкой плитке старая
            цена наезжала на номер товара. */}
        <div
          className={`mt-auto flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5 ${
            dense ? "border-t border-gray-100 pt-3" : "pt-1 md:border-t md:border-gray-100 md:pt-3"
          }`}
        >
          <div className="flex flex-wrap items-baseline gap-x-1.5">
            {price ? (
              <span
                className={`whitespace-nowrap font-bold text-neutral-text ${
                  dense ? "text-sm" : "text-[15px] md:text-base"
                }`}
              >
                {price}
              </span>
            ) : (
              <span className="text-xs text-gray-400">Цена не указана</span>
            )}
            {oldPrice ? (
              <span className="whitespace-nowrap text-xs text-gray-400 line-through">
                {oldPrice}
              </span>
            ) : null}
          </div>
          <span className="shrink-0 text-[11px] text-gray-400 md:text-xs">#{product.id}</span>
        </div>

        {dense ? null : (
          <div className="hidden items-center gap-1.5 border-t border-gray-100 pt-3 text-sm font-semibold md:flex">
            {href ? (
              <span className="inline-flex items-center gap-1.5 text-primary">
                <span className="material-symbols-outlined text-base">edit</span>
                Редактировать
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-gray-400">
                <span className="material-symbols-outlined text-base">edit_off</span>
                Компания не указана
              </span>
            )}
          </div>
        )}
      </div>
    </>
  );

  const shell = `group flex flex-col overflow-hidden rounded-xl border border-gray-100 shadow-sm transition-all duration-base ease-settle ${
    draft ? "bg-gray-50" : "bg-white"
  }`;

  if (!href) {
    return <div className={shell}>{body}</div>;
  }

  return (
    <Link
      href={href}
      // Из шторки товар открывается соседней вкладкой: уход по ссылке закрыл бы
      // список категории, к которому человек вернётся следующим же действием.
      {...(dense ? { target: "_blank", rel: "noopener noreferrer" } : {})}
      className={`${shell} md:hover:-translate-y-1 md:hover:shadow-md focus:outline-none focus:ring-2 focus:ring-primary/40`}
      aria-label={`Открыть товар ${name}${dense ? " в новой вкладке" : ""}`}
    >
      {body}
    </Link>
  );
}
