/**
 * Промокод БЛАГО (скидка компании, NEC-612): чистая логика без рантайм-импортов.
 *
 * Отдельный файл от `company-discount.ts` не по размеру: его герметично
 * проверяет `npm run test:discounts`, а Node берёт `.ts` напрямую только пока
 * в модуле нет импортов, которые надо собирать.
 *
 * Скидка компании больше не снижает цену на витрине. Покупатель видит её
 * только в корзине приложения, промокодом «БЛАГО»; карточки товара на сайте и
 * в приложении показывают полную цену. Поэтому `priceOffer` знает только
 * собственную акцию товара (`old_price`), а поля `company_discount_*` сайт не
 * читает нигде: сервер один релиз ещё присылает их `null`-ами.
 *
 * Здесь вопросы, у каждого из которых один ответ на весь сайт:
 * - какую цену зачёркивать и какой процент называть (`priceOffer`);
 * - как назвать срок (`untilLabel`, `termLabel`): последним днём действия;
 * - что форма не отпустит на сервер и какое тело уйдёт в `PUT`
 *   (`validateDiscountForm`, `buildDiscountBody`);
 * - что написать у товара в списке выбора (`productNote`) и в итоге внизу
 *   экрана (`coverSummary`);
 * - как читать дерево категорий для выбора (`categoryTree`,
 *   `coveringCategory`, `toggleCategory`, `sectionOf`, `coveredBy`).
 */

/** Охват на сервере: `all` — весь каталог; `selected` — отмеченные разделы и товары. */
export type DiscountScope = "all" | "selected";

/**
 * Три карточки «На какие товары» на экране.
 *
 * На сервере вариантов два, а флажок «без своей акции» отдельный. «Товары без
 * своей акции» — это `all` с флажком: так же сервер читает старое слово
 * `regular`, так же миграция 201 перевела хранимые строки. У «Выбранных»
 * флажок свой, он стоит под деревом разделов.
 */
export type PromoMode = "all" | "regular" | "selected";

export const MODES: { id: PromoMode; title: string; desc: string }[] = [
  { id: "all", title: "Все товары", desc: "Скидка на весь каталог компании" },
  {
    id: "regular",
    title: "Товары без своей акции",
    desc: "Товары со своей скидкой остаются по своей цене",
  },
  { id: "selected", title: "Выбранные разделы и товары", desc: "Разделы целиком и отдельные товары" },
];

/** Подписи охвата для сводки админа: там строка приходит с сервера как есть. */
export const SCOPE_TITLES: Record<DiscountScope, string> = {
  all: "Весь каталог",
  selected: "Выбранные категории и товары",
};

/** Подпись охвата для строки, которая пришла с сервера: старая строка могла нести другое слово. */
export function scopeTitle(scope: string): string {
  return SCOPE_TITLES[scope as DiscountScope] ?? SCOPE_TITLES.all;
}

export const END_REASON_TITLES: Record<string, string> = {
  expired: "Закончилась",
  cancelled: "Снята",
  replaced: "Заменена",
};

/** Готовые размеры скидки; любой другой вводится в поле «или своя». */
export const PERCENT_PRESETS = ["5", "10", "15", "20"];

export const MAX_DAYS_AHEAD = 365;
/** Те же пределы держит сервер (`MAX_CATEGORIES`, `MAX_PRODUCTS`) и отвечает 422. */
export const MAX_CATEGORIES = 100;
export const MAX_PRODUCTS = 1000;

const MSK_DAY = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Europe/Moscow",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

const MSK_LONG = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  day: "numeric",
  month: "long",
});

const MSK_SHORT = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow",
  day: "numeric",
  month: "short",
});

/** День по Москве в виде `YYYY-MM-DD`: в этой зоне сервер считает срок. */
export function moscowDay(now: Date = new Date()): string {
  return MSK_DAY.format(now);
}

/** Сдвинуть день на `days` суток. Считается в UTC: у даты без времени пояса нет. */
export function addDays(day: string, days: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/**
 * Последняя секунда действия скидки.
 *
 * Сервер хранит момент окончания — полночь следующего дня по Москве. Человеку
 * называют день, по который скидка действует включительно, поэтому от момента
 * отнимается секунда. API отдаёт его строкой ISO, Typesense — секундами.
 */
function lastMoment(endsAt: string | number | null | undefined): Date | null {
  if (endsAt == null || endsAt === "") return null;
  const ms = typeof endsAt === "number" ? endsAt * 1000 : Date.parse(endsAt);
  if (!Number.isFinite(ms)) return null;
  return new Date(ms - 1000);
}

/** «до 20 октября» или «до 20 окт»; `null`, если срока нет. */
export function untilLabel(
  endsAt: string | number | null | undefined,
  form: "long" | "short",
): string | null {
  const moment = lastMoment(endsAt);
  if (!moment) return null;
  if (form === "long") return `до ${MSK_LONG.format(moment)}`;
  // У короткого месяца ru-RU ставит точку: «20 окт.». В плашке она лишняя.
  return `до ${MSK_SHORT.format(moment).replace(/\.$/, "")}`;
}

/**
 * Процент между двумя ценами: «13» для 45 900 против 52 900.
 *
 * `null` — процента нет: цены неизвестны, старая не больше новой, или разница
 * меньше процента. «−0%» рядом с зачёркнутой ценой читается как сбой, а не как
 * маленькая скидка.
 */
export function percentOff(
  price: number | null | undefined,
  oldPrice: number | null | undefined,
): number | null {
  if (typeof price !== "number" || typeof oldPrice !== "number") return null;
  if (!(oldPrice > 0) || !(price >= 0) || price >= oldPrice) return null;
  const percent = Math.round((1 - price / oldPrice) * 100);
  return percent >= 1 ? percent : null;
}

export type PriceOfferInput = {
  /** Цена, которую показывают крупно: полная, промокод в ней не учтён. */
  price: number | null | undefined;
  /** Старая цена товара: его собственная акция. */
  oldPrice?: number | null;
  /** `has_discount` из Typesense. `false` гасит старую цену. */
  hasOwnSale?: boolean;
};

export type PriceOffer = {
  /** Что зачеркнуть рядом с ценой; `null` — нечего. */
  struck: number | null;
  /** Какой процент назвать; `null` — не называть. */
  percent: number | null;
};

/** Что нарисовать рядом с ценой: старую цену и процент, если у товара своя акция. */
export function priceOffer(input: PriceOfferInput): PriceOffer {
  const price = typeof input.price === "number" ? input.price : null;
  const oldPrice = typeof input.oldPrice === "number" ? input.oldPrice : null;
  const ownSale =
    input.hasOwnSale !== false && oldPrice !== null && price !== null && oldPrice > price;
  const struck = ownSale ? oldPrice : null;
  return { struck, percent: percentOff(price, struck) };
}

const DAY_LONG = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "UTC",
  day: "numeric",
  month: "long",
  year: "numeric",
});

/**
 * Срок под купоном: «До 31 декабря 2026 г. включительно» или «Без срока…».
 *
 * Берёт день из формы (`YYYY-MM-DD`), а не момент с сервера: подпись меняется
 * вместе с полем, ещё до сохранения. У дня без времени пояса нет, поэтому он
 * читается в UTC и сдвинуться на соседние сутки не может.
 */
export function termLabel(dated: boolean, endsOn: string): string {
  if (!dated) return "Без срока, пока вы его не снимете";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(endsOn)) return "Последний день не выбран";
  return `До ${DAY_LONG.format(new Date(`${endsOn}T00:00:00Z`))} включительно`;
}

/**
 * Поле «или своя» и сегменты 5/10/15/20.
 *
 * `typed` — текст, который человек набирает в поле прямо сейчас; `null` — поле
 * не в работе (не в фокусе или нажат сегмент). Пока поле в работе, оно
 * показывает набранное как есть, а сегмент не подсвечивается: иначе «5» по
 * дороге к «50» стало бы сегментом, поле опустело бы, и следующая «0» дала бы
 * «0». Вне работы совпадение с готовым размером показывается сегментом.
 */
export function percentFieldView(
  percent: string,
  typed: string | null,
): { fieldValue: string; activePreset: string | null } {
  if (typed !== null) return { fieldValue: typed, activePreset: null };
  const value = percent.trim();
  const preset = PERCENT_PRESETS.includes(value) ? value : null;
  return { fieldValue: preset ? "" : percent, activePreset: preset };
}

/**
 * Товар в наборе.
 *
 * Сервер в `discount.products` отдаёт id, название, артикул и `on_sale`.
 * Остальное есть только у товара, отмеченного в этот заход из поиска: цена,
 * миниатюра и разделы (`category_ids` — сам раздел и все его предки, как в
 * документе Typesense). По ним видно, что товар уже входит в отмеченный раздел.
 */
export type PickedProduct = {
  id: number;
  name: string;
  sku?: string | null;
  on_sale: boolean;
  category_ids?: number[];
  category_name?: string | null;
  image_thumbnail?: string | null;
  price?: number | null;
  old_price?: number | null;
};

export type DiscountForm = {
  percent: string;
  mode: PromoMode;
  /** «До даты»; без неё скидка бессрочная, и `endsOn` не в счёт. */
  dated: boolean;
  /** `YYYY-MM-DD`. */
  endsOn: string;
  /** Флажок «Пропускать товары со своей акцией»: только при «Выбранных». */
  excludeOnSale: boolean;
  /** Отмеченные разделы. Подразделы отмеченного сюда не попадают: он их покрывает. */
  categoryIds: number[];
  products: PickedProduct[];
};

/** Новый промокод: кнопка «Добавить промокод БЛАГО» начинает с него. */
export const DRAFT_FORM: DiscountForm = {
  percent: "10",
  mode: "all",
  dated: false,
  endsOn: "",
  excludeOnSale: true,
  categoryIds: [],
  products: [],
};

/** Форма из скидки сервера. `all` с флажком — вторая карточка, «без своей акции». */
export function formOf(discount: {
  percent: number;
  scope: string;
  exclude_on_sale: boolean;
  ends_on: string | null;
  categories?: { id: number }[];
  products?: PickedProduct[];
}): DiscountForm {
  const selected = discount.scope === "selected";
  return {
    percent: String(discount.percent),
    mode: selected ? "selected" : discount.exclude_on_sale ? "regular" : "all",
    dated: discount.ends_on !== null,
    endsOn: discount.ends_on ?? "",
    // У «Выбранных» флажок свой; у остальных он уже выражен карточкой, и при
    // переходе к «Выбранным» человек найдёт его включённым, как в новом.
    excludeOnSale: selected ? discount.exclude_on_sale : true,
    categoryIds: (discount.categories ?? []).map((category) => category.id),
    products: discount.products ?? [],
  };
}

/** Правильный ли размер скидки: целое от 1 до 99. */
export function percentValue(raw: string): number | null {
  const text = raw.trim();
  if (!/^\d+$/.test(text)) return null;
  const value = Number(text);
  return value >= 1 && value <= 99 ? value : null;
}

export const PERCENT_ERROR = "Скидка должна быть целым числом от 1 до 99.";
export const SELECTION_ERROR = "Отметьте хотя бы один раздел или товар.";

/**
 * Отмеченный раздел, в котором лежит товар; `null` — не лежит или неизвестно
 * (у товара из ответа сервера разделов нет).
 */
export function sectionOf(
  product: { category_ids?: number[] },
  categoryIds: number[],
): number | null {
  if (!product.category_ids?.length || categoryIds.length === 0) return null;
  const own = new Set(product.category_ids);
  return categoryIds.find((id) => own.has(id)) ?? null;
}

/**
 * Раздел, который сам даёт товару скидку; `null` — не даёт.
 *
 * Правило сервера: товар получает скидку, если выбран поштучно ИЛИ лежит в
 * отмеченном разделе и не отсечён флажком (флажок и своя акция). Акционный
 * товар в разделе под флажком раздел не берёт, поэтому его можно и нужно
 * отметить поштучно, а отметка должна уехать на сервер.
 */
export function coveredBy(
  product: { category_ids?: number[]; on_sale?: boolean },
  categoryIds: number[],
  excludeOnSale: boolean,
): number | null {
  if (excludeOnSale && product.on_sale) return null;
  return sectionOf(product, categoryIds);
}

/**
 * Товары, отмеченные поштучно и не покрытые разделом.
 *
 * Покрытый отметку не теряет (снимут раздел — найдут его отмеченным), но ни в
 * счёт «Выбранные · N», ни в тело запроса не идёт: его и так возьмёт раздел.
 */
export function separatePicks(
  form: Pick<DiscountForm, "products" | "categoryIds" | "excludeOnSale">,
): PickedProduct[] {
  return form.products.filter(
    (product) => coveredBy(product, form.categoryIds, form.excludeOnSale) === null,
  );
}

export type DiscountFormErrors = Partial<Record<"percent" | "endsOn" | "selection", string>>;

/**
 * Что не так в форме. Те же границы проверяет сервер и отвечает 400 или 422;
 * здесь они повторены, чтобы ошибка встала у поля до запроса.
 */
export function validateDiscountForm(form: DiscountForm, today: string): DiscountFormErrors {
  const errors: DiscountFormErrors = {};

  if (percentValue(form.percent) === null) errors.percent = PERCENT_ERROR;

  if (form.dated) {
    if (!form.endsOn) {
      errors.endsOn = "Выберите последний день";
    } else if (form.endsOn < today) {
      errors.endsOn = "Этот день уже прошёл";
    } else if (form.endsOn > addDays(today, MAX_DAYS_AHEAD)) {
      errors.endsOn = "Промокод можно поставить не дольше чем на год";
    }
  }

  if (form.mode === "selected") {
    const picks = separatePicks(form);
    if (form.categoryIds.length === 0 && picks.length === 0) {
      errors.selection = SELECTION_ERROR;
    } else if (form.categoryIds.length > MAX_CATEGORIES) {
      errors.selection = `Разделов можно отметить не больше ${MAX_CATEGORIES}.`;
    } else if (picks.length > MAX_PRODUCTS) {
      errors.selection = "Слишком много товаров по одному. Отметьте раздел целиком.";
    }
  }

  return errors;
}

/** Тело `PUT …/discount` — `CompanyDiscountSet` на api-server. */
export type DiscountBody = {
  percent: number;
  scope: DiscountScope;
  ends_on: string | null;
  exclude_on_sale: boolean;
  category_ids?: number[];
  product_ids?: number[];
};

/**
 * Тело запроса или ошибки формы.
 *
 * Вне «Выбранных» списков в теле нет вовсе, даже если человек успел что-то
 * отметить и передумал: отмеченное остаётся в форме (вернётся к «Выбранным» —
 * найдёт его на месте), но на сервер не едет. Без «До даты» не едет и день.
 */
export function buildDiscountBody(
  form: DiscountForm,
  today: string,
): { ok: true; body: DiscountBody } | { ok: false; errors: DiscountFormErrors } {
  const errors = validateDiscountForm(form, today);
  if (Object.keys(errors).length > 0) return { ok: false, errors };

  const selected = form.mode === "selected";
  const body: DiscountBody = {
    percent: Number(form.percent.trim()),
    scope: selected ? "selected" : "all",
    ends_on: form.dated ? form.endsOn : null,
    exclude_on_sale: selected ? form.excludeOnSale : form.mode === "regular",
  };
  if (selected) {
    body.category_ids = [...form.categoryIds];
    body.product_ids = separatePicks(form).map((product) => product.id);
  }
  return { ok: true, body };
}

function sameIds(a: number[], b: number[]): boolean {
  if (a.length !== b.length) return false;
  const set = new Set(a);
  return b.every((id) => set.has(id));
}

/**
 * Совпадает ли форма с сохранённой — по тому, что уйдёт на сервер.
 *
 * Порядок отмеченного не в счёт: сервер его не хранит. Отмеченное вне
 * «Выбранных», день без «До даты» и флажок вне «Выбранных» тоже не в счёт: в
 * тело они не едут, и вернуться к сохранённому — не правка.
 */
export function sameDiscountForm(a: DiscountForm, b: DiscountForm): boolean {
  if (a.percent.trim() !== b.percent.trim() || a.mode !== b.mode || a.dated !== b.dated) {
    return false;
  }
  if (a.dated && a.endsOn !== b.endsOn) return false;
  if (a.mode !== "selected") return true;
  return (
    a.excludeOnSale === b.excludeOnSale &&
    sameIds(a.categoryIds, b.categoryIds) &&
    sameIds(
      separatePicks(a).map((product) => product.id),
      separatePicks(b).map((product) => product.id),
    )
  );
}

/** Пометка у строки товара в списке выбора; `null` — пометки нет. */
export type ProductNote = { text: string; warn: boolean };

/**
 * Что написать под товаром.
 *
 * Отмеченный руками товар главнее флажка: сервер даст ему промокод и поверх
 * своей акции. Сохранить это не мешает, но узнать об этом надо до сохранения.
 * Товар со своей акцией в отмеченном разделе при включённом флажке, наоборот,
 * под промокод не попадёт, хотя галочка у него стоит.
 */
export function productNote(input: {
  onSale: boolean;
  picked: boolean;
  /** Название отмеченного раздела, в котором лежит товар; `null` — не лежит. */
  sectionName: string | null;
  excludeOnSale: boolean;
}): ProductNote | null {
  if (input.sectionName !== null) {
    if (!(input.onSale && input.excludeOnSale)) {
      return { text: `Уже входит: раздел «${input.sectionName}»`, warn: false };
    }
    if (!input.picked) {
      return {
        text: "Своя акция: из раздела под промокод не попадёт. Отметьте, чтобы дать скидку",
        warn: true,
      };
    }
  }
  if (input.onSale && input.picked) {
    return { text: "Своя акция. Скидка БЛАГО добавится к ней", warn: true };
  }
  if (input.onSale) return { text: "Своя акция", warn: false };
  return null;
}

/** «3 товара»: правило множественного числа приезжает снаружи, из `lib/format.ts`. */
export type Plural = (count: number, one: string, few: string, many: string) => string;

/**
 * Строка охвата в карточке купона: «Примерно 216 товаров · 1 раздел целиком и
 * 2 товара отдельно», «Все товары компании», «Действует на 216 товаров».
 *
 * Пока форма правится, число — оценка: товары отмеченных разделов (под
 * флажком без акционных) плюс товары по одному. У сохранённой формы оно
 * точное, `products_affected` из ответа сервера.
 *
 * `plural` — из `lib/format.ts`: сюда его не импортировать (модуль без
 * рантайм-импортов), а своя копия правила разошлась бы с общей.
 */
export function coverageLine(
  input: {
    mode: PromoMode;
    categoryCount: number;
    categoryProducts: number;
    separateCount: number;
    /** Точное число от сервера, когда форма совпадает с сохранённой. */
    exact: number | null;
  },
  plural: Plural,
): string {
  const goods = (count: number) => plural(count, "товар", "товара", "товаров");
  const parts: string[] = [];
  if (input.mode === "selected") {
    if (input.categoryCount) {
      parts.push(`${plural(input.categoryCount, "раздел", "раздела", "разделов")} целиком`);
    }
    if (input.separateCount) parts.push(`${goods(input.separateCount)} отдельно`);
  }
  const detail = parts.length ? ` · ${parts.join(" и ")}` : "";
  if (input.exact !== null) {
    // Ноль бывает настоящим: раздел из одних акционных товаров при флажке.
    if (input.exact === 0) return `Пока не действует ни на один товар${detail}`;
    return `Действует на ${goods(input.exact)}${detail}`;
  }
  if (input.mode === "all") return "Все товары компании";
  if (input.mode === "regular") return "Товары без своей акции";
  if (parts.length === 0) return "Выберите разделы или товары";
  return `Примерно ${goods(input.categoryProducts + input.separateCount)}${detail}`;
}

/** Категория для выбора — `category_options` из ответа `GET …/discount`. */
export type CategoryOption = {
  id: number;
  name: string;
  parent_id: number | null;
  /** Живые товары компании во всём поддереве. */
  products_count: number;
  /** Из них со своей акцией. Старый сервер поля не присылает. */
  on_sale_count?: number;
};

export type CategoryNode = CategoryOption & { children: CategoryNode[] };

/**
 * Дерево из плоского списка. Порядок — как прислал сервер.
 *
 * Категория, чей родитель в список не попал, встаёт корнем: потерять ветку с
 * товарами хуже, чем показать её на уровень выше.
 */
export function categoryTree(options: CategoryOption[]): CategoryNode[] {
  const nodes = new Map<number, CategoryNode>();
  for (const option of options) nodes.set(option.id, { ...option, children: [] });
  const roots: CategoryNode[] = [];
  for (const option of options) {
    const node = nodes.get(option.id)!;
    const parent = option.parent_id === null ? undefined : nodes.get(option.parent_id);
    if (parent && parent !== node) parent.children.push(node);
    else roots.push(node);
  }
  return roots;
}

/** Отмеченный предок, который уже покрывает категорию; `null` — такого нет. */
export function coveringCategory(
  id: number,
  selected: number[],
  options: CategoryOption[],
): number | null {
  const parents = new Map(options.map((option) => [option.id, option.parent_id]));
  const chosen = new Set(selected);
  // `seen` — страховка от цикла в данных: дерево из базы его не содержит, но
  // зависшая вкладка была бы слишком дорогой ценой за чужую ошибку.
  const seen = new Set<number>([id]);
  let current = parents.get(id) ?? null;
  while (current !== null && !seen.has(current)) {
    if (chosen.has(current)) return current;
    seen.add(current);
    current = parents.get(current) ?? null;
  }
  return null;
}

/**
 * Отметить категорию или снять отметку.
 *
 * Отмеченный родитель покрывает подкатегории, поэтому их отметки снимаются: в
 * наборе они ничего не добавили бы, а предел в сто категорий съели бы.
 */
export function toggleCategory(
  selected: number[],
  id: number,
  options: CategoryOption[],
): number[] {
  if (selected.includes(id)) return selected.filter((other) => other !== id);
  const kept = selected.filter((other) => coveringCategory(other, [id], options) === null);
  return [...kept, id];
}

/** Дерево по порядку обхода, с глубиной: для списка «Все разделы / …» над товарами. */
export function flattenTree(
  roots: CategoryNode[],
  depth = 0,
): { id: number; name: string; depth: number }[] {
  return roots.flatMap((node) => [
    { id: node.id, name: node.name, depth },
    ...flattenTree(node.children, depth + 1),
  ]);
}

/**
 * Отмеченные разделы, которых нет в дереве: их товары разошлись или удалены.
 *
 * В дереве их не снять, а сервер на них отвечает 422, поэтому экран
 * перечисляет их отдельно, с кнопкой «убрать». Название — из самой скидки.
 */
export function orphanCategories(
  categoryIds: number[],
  options: CategoryOption[],
  known: { id: number; name: string }[],
): { id: number; name: string }[] {
  const present = new Set(options.map((option) => option.id));
  const names = new Map(known.map((category) => [category.id, category.name]));
  return categoryIds
    .filter((id) => !present.has(id))
    .map((id) => ({ id, name: names.get(id) ?? `Раздел #${id}` }));
}

/**
 * Сколько товаров дают отмеченные разделы. Вложенных отметок нет
 * (`toggleCategory`), поэтому сумма. Под флажком акционные разделом не
 * берутся и вычитаются; отмеченные из них поштучно считает `separatePicks`.
 */
export function categoryProducts(
  categoryIds: number[],
  options: CategoryOption[],
  excludeOnSale: boolean,
): number {
  const byId = new Map(options.map((option) => [option.id, option]));
  return categoryIds.reduce((sum, id) => {
    const option = byId.get(id);
    if (!option) return sum;
    return sum + option.products_count - (excludeOnSale ? (option.on_sale_count ?? 0) : 0);
  }, 0);
}
