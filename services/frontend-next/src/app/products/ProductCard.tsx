"use client";

import { formatPrice, type ProductDoc } from "@/lib/products";
import { PriceOffer } from "@/components/product/PriceOffer";
import { PRODUCT_SHELF_LABEL, productShelf, type ProductShelf } from "@/lib/visibility";
import { Icon } from "@/components/icons/Icon";
import { SelectCheck } from "@/components/cabinet/SelectionBar";

/**
 * Плитка товара: фотография, под ней название, артикул и цена.
 *
 * Ссылка — вся плитка целиком, а не строчка «Редактировать» в углу. Открыть
 * товар это единственное, что с плиткой можно сделать, и на телефоне ширина
 * колонки — половина экрана: отдельная ссылка внизу занимала бы строку под то,
 * ради чего сюда и нажимают. Обычный `<a>`, а не `next/link`: префетч сетки из
 * двенадцати плиток стоил бы двенадцати документов ради одного нажатия.
 *
 * Адрес приезжает пропом, а не собирается здесь: та же плитка стоит в админке,
 * и карточка товара у неё лежит по своему адресу (`lib/product-scope.ts`).
 *
 * **Помечено только то, что покупатель не видит.** Товар на витрине — ожидаемое
 * состояние, и сто тридцать одинаковых плашек подряд не сообщают ничего.
 * Помечены исключения, и их три, в порядке важности:
 *
 *  • «Ждёт категории» — папка выгрузки не разложена, и на витрину товар не
 *    выйдет, что бы ни стояло в публикации;
 *  • «Черновик» — компания сама решила его не показывать;
 *  • «Не виден покупателям» — опубликован, но в каталог не попадает (NEC-412).
 *    Почему именно, говорит карточка товара: причина может быть у самого
 *    товара (категория на проверке) или у всей компании, и в плашку она не
 *    помещается.
 *
 * Черновик серый и с пунктиром: это выбор, а не беда. Два других жёлтые: товар
 * хотят показывать, а он не показывается, и с этим можно что-то сделать. У
 * всех трёх вуаль на обложке: плитка мелкая, и значок по отдельности теряется
 * на быстрой прокрутке.
 *
 * «Нет в наличии» — отдельная плашка под первой, без вуали: товар при этом
 * виден, просто купить его сейчас нельзя.
 */
type TileState = Exclude<ProductShelf, "on_shelf"> | null;

export function ProductCard({
  product,
  href,
  shelfBlocked = false,
  selecting = false,
  selected = false,
  onToggleSelect,
}: {
  product: ProductDoc;
  /** Куда ведёт плитка: карточка товара в этом кабинете. */
  href: string;
  /**
   * Витрину закрыла компания целиком (не проверена, скрыта, нет города). Тогда
   * не виден ни один опубликованный товар, даже с `is_public: true` в индексе.
   */
  shelfBlocked?: boolean;
  /** Режим выбора: на плитке галочка, нажатие по плитке выбирает, а не открывает. */
  selecting?: boolean;
  selected?: boolean;
  onToggleSelect?: () => void;
}) {
  const name = product.name || "Без названия";
  const shelf = productShelf(product, shelfBlocked);
  const state: TileState = shelf === "on_shelf" ? null : shelf;
  const problem = state === "no_category" || state === "hidden";
  const outOfStock = product.in_stock === false;
  // Значок выбирается здесь, а не внутри `name={...}`: генератор карты значков
  // считает именем любую строку в этом выражении, и `"no_category"` рядом
  // уронил бы `icons:check` на несуществующем контуре.
  const noCategory = state === "no_category";
  const isDraft = state === "draft";
  const badgeIcon = noCategory ? "category" : isDraft ? "draft" : "visibility_off";

  const price = product.price != null ? formatPrice(product.price) : null;

  return (
    <a
      href={href}
      title={name}
      aria-selected={selecting ? selected : undefined}
      onClick={(event) => {
        if (!selecting) return;
        event.preventDefault();
        onToggleSelect?.();
      }}
      className={`group relative flex flex-col overflow-hidden rounded-xl border transition-shadow duration-base ease-out md:transition-all md:hover:-translate-y-1 ${
        selected ? "ring-2 ring-primary" : ""
      } ${
        state === "draft"
          ? "border-dashed border-gray-300 bg-gray-50"
          : problem
            ? "border-amber-300 bg-white md:hover:shadow-md"
            : "border-gray-100 bg-white shadow-sm md:hover:shadow-md"
      }`}
    >
      <div className="relative aspect-[4/3] w-full overflow-hidden bg-[#f0f2f4]">
        {selecting ? (
          <SelectCheck
            checked={selected}
            label={selected ? `Снять выбор: ${name}` : `Выбрать: ${name}`}
            onChange={() => onToggleSelect?.()}
            className="absolute right-0 top-0 z-20"
          />
        ) : null}
        {product.image_thumbnail ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={product.image_thumbnail}
            alt=""
            loading="lazy"
            className="size-full object-cover md:transition-transform md:duration-drift md:group-hover:scale-105"
          />
        ) : (
          <div className="flex size-full items-center justify-center">
            <Icon name="image" className="text-4xl text-gray-300 md:text-5xl" />
          </div>
        )}

        {/* Вуаль поверх фотографии, а не opacity на всей плитке: название и
            цену скрытого товара читать надо так же, как у остальных. */}
        {state ? (
          <span
            className={`pointer-events-none absolute inset-0 ${
              state === "draft" ? "bg-gray-50/55" : "bg-white/40"
            }`}
            aria-hidden="true"
          />
        ) : null}

        {state || outOfStock ? (
          <span className="absolute left-1.5 top-1.5 z-10 flex max-w-[calc(100%-12px)] flex-col items-start gap-1">
            {state ? (
              <span
                className={`inline-flex max-w-full items-center gap-1 rounded-md py-0.5 pl-1.5 pr-2 text-[11px] font-bold leading-[15px] text-white ${
                  state === "draft" ? "bg-gray-500" : "bg-amber-500"
                }`}
              >
                <Icon name={badgeIcon} className="shrink-0 text-[13px]" />
                <span className="truncate">{PRODUCT_SHELF_LABEL[state]}</span>
              </span>
            ) : null}
            {outOfStock ? (
              <span className="inline-flex items-center rounded-md bg-white/95 px-1.5 py-0.5 text-[11px] font-bold leading-[15px] text-gray-700 ring-1 ring-inset ring-gray-200">
                Нет в наличии
              </span>
            ) : null}
          </span>
        ) : null}
      </div>

      <div className="flex flex-1 flex-col gap-1 p-2.5 md:gap-1.5 md:p-4">
        <h3 className="line-clamp-2 text-[13px] font-bold leading-[17px] text-neutral-text md:text-[15px] md:leading-5">
          {name}
        </h3>
        {product.sku ? (
          <p className="truncate text-[11px] leading-[15px] text-neutral-text-secondary md:text-xs">
            Арт. {product.sku}
          </p>
        ) : null}

        {/* Цена прижата к низу: у соседних плиток названия в одну и в две
            строки, и без этого цены стояли бы на разной высоте. */}
        <div className="mt-auto flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5 pt-1">
          {price ? (
            <>
              <b className="whitespace-nowrap text-[15px] font-bold tracking-[-0.01em] text-neutral-text md:text-base">
                {product.is_custom ? (
                  <span className="mr-0.5 text-xs font-medium text-gray-500">от</span>
                ) : null}
                {price}
              </b>
              {/* Процент стоит здесь, а не плашкой на обложке: он описывает
                  цену, а не фотографию. Какую цену зачёркивать, решает
                  `PriceOffer`. */}
              <PriceOffer
                size="tile"
                price={product.price}
                oldPrice={product.old_price}
                hasOwnSale={product.has_discount === true}
              />
            </>
          ) : (
            <span className="text-xs text-gray-400">Цена не указана</span>
          )}
        </div>
      </div>
    </a>
  );
}
