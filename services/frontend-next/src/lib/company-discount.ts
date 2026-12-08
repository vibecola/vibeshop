/**
 * Промокод БЛАГО (скидка компании, NEC-612): типы и запросы экрана скидки.
 *
 * Компания ставит одну скидку: процент, охват (весь каталог или отмеченные
 * разделы и товары), флажок «без своей акции» и последний день. Цены в
 * товарах она не меняет: покупатель видит её только в корзине приложения,
 * промокодом «БЛАГО».
 *
 * Экран один на кабинет и админку, и различаются они только адресом ручек:
 * кабинет берёт компанию из сессии (`/api/companies/me/discount`), админ
 * называет её в адресе (`/api/admin/companies/{id}/discount`). Правила у
 * сервера одни и те же.
 *
 * Типы держатся в синхроне с `app/models/company_discounts.py` на api-server.
 * Логика формы — в `company-discount-logic.ts`, её проверяет
 * `npm run test:discounts`.
 *
 * Контракт: api-server/docs/company-discounts-api.md.
 */

import { apiFetch, errorFrom } from "./auth-client";
import type { CategoryOption, DiscountBody, PickedProduct } from "./company-discount-logic";

export type CompanyDiscount = {
  id: number;
  percent: number;
  /** `all` или `selected`. Строкой: у старой строки истории могло быть другое слово. */
  scope: string;
  exclude_on_sale: boolean;
  /** Момент окончания: полночь по Москве после последнего дня. У бессрочной `null`. */
  ends_at: string | null;
  /** Последний день действия, `YYYY-MM-DD`. Его компания и выбирала; могла не выбрать. */
  ends_on: string | null;
  created_at: string;
  ended_at: string | null;
  /** `expired`, `cancelled`, `replaced`; у действующей `null`. */
  end_reason: string | null;
  /** Набор у действующей скидки; в истории и в сводке админа пуст. */
  categories: { id: number; name: string }[];
  products: PickedProduct[];
};

export type CurrentDiscount = {
  discount: CompanyDiscount | null;
  /** На сколько товаров скидка распространяется сейчас. Без скидки 0. */
  products_affected: number;
  /** Ветки, где у компании есть живые товары, вместе с предками. */
  category_options: CategoryOption[];
};

/** Ответ или текст ошибки, который можно показать человеку как есть. */
export type Result<T> = { ok: true; data: T } | { ok: false; error: string };

/** Чья скидка: `null` — своя, из сессии; число — компания глазами админа. */
export type DiscountOwner = number | null;

function discountPath(owner: DiscountOwner): string {
  return owner === null ? "/api/companies/me/discount" : `/api/admin/companies/${owner}/discount`;
}

async function read<T>(response: Response | null, fallback: string): Promise<Result<T>> {
  if (!response || !response.ok) return { ok: false, error: await errorFrom(response, fallback) };
  const data = (await response.json().catch(() => null)) as T | null;
  if (data === null) return { ok: false, error: fallback };
  return { ok: true, data };
}

export async function fetchCurrentDiscount(owner: DiscountOwner): Promise<Result<CurrentDiscount>> {
  return read(await apiFetch(discountPath(owner)), "Не удалось загрузить промокод");
}

/** Поставить скидку или заменить действующую. */
export async function saveDiscount(
  owner: DiscountOwner,
  body: DiscountBody,
): Promise<Result<CurrentDiscount>> {
  return read(
    await apiFetch(discountPath(owner), { method: "PUT", body }),
    "Не удалось сохранить промокод",
  );
}

export async function cancelDiscount(owner: DiscountOwner): Promise<Result<null>> {
  const response = await apiFetch(discountPath(owner), { method: "DELETE" });
  // 404 в кабинете: скидку уже сняли в соседней вкладке или она только что
  // истекла. Для компании это тот же исход, которого она и хотела. В админке
  // 404 называется словами сервера: «снимать было нечего» (или компании нет)
  // админ должен увидеть, а не принять за своё снятие.
  if (response && (response.ok || (owner === null && response.status === 404))) {
    return { ok: true, data: null };
  }
  return { ok: false, error: await errorFrom(response, "Не удалось снять промокод") };
}

/** Строка сводки `/admin/discounts` — `AdminDiscountRow` на api-server. */
export type AdminDiscountRow = {
  company_id: number;
  company_name: string;
  discount: CompanyDiscount;
  categories_count: number;
  products_count: number;
  created_by_kind: "company" | "admin";
  created_by_user_id: number | null;
  orders_30d: number;
  /** Рубли. `Decimal` на сервере, поэтому может приехать строкой. */
  promo_discount_30d: number | string;
};

export type AdminDiscounts = { items: AdminDiscountRow[]; total: number };

export const ADMIN_DISCOUNTS_PAGE = 50;

export async function fetchAdminDiscounts(params: {
  status: "active" | "all";
  q: string;
  offset: number;
}): Promise<Result<AdminDiscounts>> {
  const query = new URLSearchParams({
    status: params.status,
    limit: String(ADMIN_DISCOUNTS_PAGE),
    offset: String(params.offset),
  });
  if (params.q.trim()) query.set("q", params.q.trim());
  return read(await apiFetch(`/api/admin/discounts?${query}`), "Не удалось загрузить промокоды");
}
