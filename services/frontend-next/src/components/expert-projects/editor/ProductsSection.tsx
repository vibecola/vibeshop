"use client";

import { useState } from "react";

import { Icon } from "@/components/icons";
import { formatPrice, type PickedProduct } from "@/lib/interior-products";

import { ProductsSheet } from "./ProductsSheet";

/**
 * Товары сборного интерьера — порт секции «Товары в интерьере» из
 * expert-idea.js.
 *
 * Ради этой секции интерьер и существует: без товаров он ничем не отличается
 * от работы в портфолио, и опубликовать его нельзя. Поэтому пустое состояние
 * здесь не нейтральное, а зовущее, и счётчик стоит в заголовке.
 *
 * Снятый товар не уходит на сервер сразу: набор целиком уезжает одним PUT при
 * сохранении. Так же, как с фотографиями, — чтобы «Отмена» возвращала не
 * только карточку на экран, но и связь в базе.
 */

type Props = {
  products: PickedProduct[];
  onChange: (products: PickedProduct[]) => void;
  /**
   * Куда ведёт плитка товара. По умолчанию — каталог специалиста; админка
   * ведёт в карточку товара у компании: каталог специалиста под админской
   * сессией не открывается.
   */
  productHref?: (product: PickedProduct) => string;
};

const expertProductHref = (product: PickedProduct) => `/expert/catalog/${product.id}`;

export function ProductsSection({
  products,
  onChange,
  productHref = expertProductHref,
}: Props) {
  const [pickerOpen, setPickerOpen] = useState(false);

  function remove(productId: number) {
    onChange(products.filter((product) => product.id !== productId));
  }

  return (
    <section
      // Якорь для «добавьте хотя бы один товар» из полосы публикации.
      id="project-products"
      tabIndex={-1}
      className="rounded-xl border border-gray-100 bg-white p-5 shadow-sm md:p-8 dark:border-gray-700 dark:bg-[#1a2632]"
    >
      <div className="mb-5 flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-neutral-text dark:text-white">
            <Icon name="shopping_bag" className="text-[22px] text-primary" />
            Товары в интерьере
            {products.length ? (
              <span className="rounded-full bg-primary/10 px-2 py-0.5 text-xs font-semibold text-primary">
                {products.length}
              </span>
            ) : null}
          </h2>
          <p className="mt-1 text-xs text-gray-400">
            Добавьте товары из каталога, которые использованы в этом интерьере. Покупатели
            увидят их рядом с вашими фото.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setPickerOpen(true)}
          className="flex h-11 items-center justify-center gap-2 self-stretch rounded-lg bg-primary/10 px-4 text-sm font-semibold text-primary transition-colors hover:bg-primary/20 sm:h-auto sm:self-start sm:py-2"
        >
          <Icon name="add_shopping_cart" className="text-xl" />
          Добавить товар
        </button>
      </div>

      {products.length === 0 ? (
        <div className="flex min-h-[200px] flex-col items-center justify-center rounded-xl border-2 border-dashed border-gray-200 bg-gray-50/50 px-4 py-12 text-center dark:border-gray-700 dark:bg-gray-800/30">
          <Icon
            name="shopping_bag"
            className="mb-2 text-[44px] text-gray-300 dark:text-gray-600"
          />
          <p className="text-sm font-medium text-gray-500 dark:text-gray-400">
            Товары не добавлены
          </p>
          <p className="mt-1 text-xs text-gray-400">
            Добавьте товары из каталога: покупатели смогут заказать их прямо из вашего
            интерьера.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
          {products.map((product) => (
            <div
              key={product.id}
              className="group relative flex flex-col overflow-hidden rounded-xl border border-gray-100 bg-white transition-all hover:border-gray-300 hover:shadow-md dark:border-gray-700 dark:bg-gray-800 dark:hover:border-gray-600"
            >
              <a
                href={productHref(product)}
                target="_blank"
                rel="noopener noreferrer"
                className="block aspect-[4/3] shrink-0 overflow-hidden bg-[#f0f2f4] dark:bg-gray-900"
              >
                {product.imageUrl ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={product.imageUrl}
                    alt={product.name}
                    className="h-full w-full object-cover transition-transform duration-slow group-hover:scale-105"
                  />
                ) : (
                  <div className="flex h-full w-full items-center justify-center">
                    <Icon name="image" className="text-4xl text-gray-300 dark:text-gray-600" />
                  </div>
                )}
              </a>
              {/* Кнопка видна всегда, а не по наведению: на телефоне наводить
                  нечем, и в оригинале снять товар с карточки было нельзя. */}
              <button
                type="button"
                onClick={() => remove(product.id)}
                aria-label={`Убрать «${product.name}» из интерьера`}
                className="absolute right-2 top-2 flex size-8 items-center justify-center rounded-full bg-white/90 text-gray-400 shadow-sm transition-all hover:bg-red-50 hover:text-red-500 dark:bg-gray-900/80 dark:hover:bg-red-900/30"
              >
                <Icon name="close" className="text-base" />
              </button>
              <div className="space-y-1 p-3">
                <p className="line-clamp-2 text-sm font-semibold leading-snug text-neutral-text dark:text-white">
                  {product.name}
                </p>
                <p className="text-sm font-bold text-primary">
                  {formatPrice(product.price)}
                </p>
              </div>
            </div>
          ))}
        </div>
      )}

      <ProductsSheet
        open={pickerOpen}
        onClose={() => setPickerOpen(false)}
        linked={products}
        onAdd={(added) => onChange([...products, ...added])}
      />
    </section>
  );
}
