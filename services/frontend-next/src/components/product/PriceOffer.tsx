import { priceOffer, type PriceOfferInput } from "@/lib/company-discount-logic";
import { formatPrice } from "@/lib/products";

/**
 * Что стоит рядом с ценой товара: зачёркнутая старая цена и процент.
 *
 * Одна рамка на плитку кабинета, плитку и карточку каталога специалиста и
 * публичную страницу товара. Раньше каждая из них сама решала, показывать ли
 * старую цену и какой процент назвать, и четыре копии разошлись бы на первой
 * же правке. Решает `priceOffer`, здесь только разметка.
 *
 * Скидки компании (промокода БЛАГО) здесь нет: покупатель видит её только в
 * корзине приложения, а цена товара везде полная.
 *
 * Старая цена и процент стоят одним `span`: порознь они не значат ничего, и
 * разъехаться по разным строкам при переносе им нельзя.
 */

const SIZE = {
  tile: {
    gap: "gap-1.5",
    struck: "text-[11px] text-gray-400 md:text-xs",
    percent: "text-[11px] font-bold text-red-600 md:text-xs",
  },
  page: {
    gap: "gap-2",
    struck: "text-base text-neutral-text-secondary md:text-[17px]",
    percent: "rounded-md bg-red-500 px-1.5 py-0.5 text-xs font-bold text-white",
  },
} as const;

type Props = PriceOfferInput & { size: keyof typeof SIZE };

export function PriceOffer({ size, ...input }: Props) {
  const offer = priceOffer(input);
  if (offer.struck === null) return null;
  const style = SIZE[size];

  return (
    <span className={`inline-flex flex-wrap items-baseline ${style.gap}`}>
      <s className={`whitespace-nowrap ${style.struck}`}>{formatPrice(offer.struck)}</s>
      {offer.percent !== null ? (
        <span className={`whitespace-nowrap ${style.percent}`}>−{offer.percent}%</span>
      ) : null}
    </span>
  );
}
