"use client";

import Link from "next/link";

import { Icon } from "@/components/icons";
import { formatPrice, type PickedProduct } from "@/lib/interior-products";
import { PriceOffer } from "@/components/product/PriceOffer";

import { FavoriteButton } from "./FavoriteButton";

/**
 * Плитка товара в каталоге специалиста и в избранном.
 *
 * Одна на два экрана, потому что вопрос у них один: «что это за товар и стоит
 * ли открывать». Оригиналы держали две копии разметки, и они уже разошлись — в
 * каталоге сердце меняло вид по отметке, в избранном оно всегда было красным и
 * молча удаляло карточку. Отличается тут не плитка, а то, что делает сердце, и
 * это решает экран, а не карточка.
 *
 * Ссылка — вся плитка, а не строчка в углу: открыть товар это единственное, что
 * с ней можно сделать, а колонка на телефоне шириной в половину экрана.
 * `next/link` без префетча: карточка товара живёт в этом же сервисе, значит
 * переход клиентский и мгновенный, но тянуть на входе двадцать четыре её
 * заготовки ради одного нажатия незачем.
 *
 * Цена собрана как на `/products`: старая цена и процент завёрнуты в один
 * `span` и переносятся только вместе — «52 900 ₽» без своего процента не значит
 * ничего. Процент считается из двух цен, а не берётся плашкой на обложку: он
 * описывает цену, а не фотографию.
 */
export function CatalogCard({
  product,
  favorite,
  onFavoriteChange,
  onFavoriteSettled,
  leaving = false,
}: {
  product: PickedProduct;
  favorite: boolean;
  onFavoriteChange: (next: boolean) => void;
  onFavoriteSettled?: (ok: boolean, next: boolean) => void;
  /** Плитка уходит с экрана: гаснет и чуть уменьшается. Нужно избранному. */
  leaving?: boolean;
}) {
  const price = product.price != null ? formatPrice(product.price) : null;

  return (
    <div
      className={`relative transition-[opacity,scale] duration-base ease-out ${
        leaving ? "pointer-events-none scale-95 opacity-0" : "scale-100 opacity-100"
      }`}
    >
      <Link
        href={`/expert/catalog/${product.id}`}
        prefetch={false}
        title={product.name}
        className="group flex h-full flex-col overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm transition-shadow duration-base ease-out md:transition-all md:hover:-translate-y-1 md:hover:shadow-md"
      >
        <div className="relative aspect-[4/3] w-full overflow-hidden bg-[#f0f2f4]">
          {product.imageUrl ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={product.imageUrl}
              alt=""
              loading="lazy"
              className="size-full object-cover md:transition-transform md:duration-drift md:group-hover:scale-105"
            />
          ) : (
            <div className="flex size-full items-center justify-center">
              <Icon name="image" className="text-4xl text-gray-300 md:text-5xl" />
            </div>
          )}
        </div>

        <div className="flex flex-1 flex-col gap-1 p-2.5 md:gap-1.5 md:p-4">
          <h3 className="line-clamp-2 text-[13px] font-bold leading-[17px] text-neutral-text md:text-[15px] md:leading-5">
            {product.name}
          </h3>
          {product.category ? (
            <p className="truncate text-[11px] leading-[15px] text-neutral-text-secondary md:text-xs">
              {product.category}
            </p>
          ) : null}

          {/* Цена прижата к низу: у соседних плиток названия в одну и в две
              строки, и без этого цены стояли бы на разной высоте. */}
          <div className="mt-auto flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5 pt-1">
            {price ? (
              <>
                <b className="whitespace-nowrap text-[15px] font-bold tracking-[-0.01em] text-neutral-text md:text-base">
                  {price}
                </b>
                <PriceOffer
                  size="tile"
                  price={product.price}
                  oldPrice={product.oldPrice}
                  hasOwnSale={product.hasDiscount}
                />
              </>
            ) : (
              <span className="text-xs text-gray-400">Цена не указана</span>
            )}
          </div>
        </div>
      </Link>

      {/* Сердце стоит рядом со ссылкой, а не внутри неё: вложенная кнопка
          внутри `<a>` — невалидная разметка, и браузеры разбирают её каждый
          по-своему. */}
      <FavoriteButton
        productId={product.id}
        active={favorite}
        onChange={onFavoriteChange}
        onSettled={onFavoriteSettled}
      />
    </div>
  );
}
