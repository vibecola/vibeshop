/**
 * Комплектация дизайнера: чистая логика без рантайм-импортов.
 *
 * Отдельный файл от `procurement.ts` по той же причине, что `company-discount-logic`:
 * его герметично проверяет `npm run test:procurement`, а Node берёт `.ts` напрямую,
 * только пока в модуле нет импортов, которые надо собирать. Поэтому `money` и
 * `plural` приезжают аргументами: своя копия правил из `lib/format.ts` здесь
 * разъехалась бы с ними на первой правке.
 */

export const MAX_PROJECT_FILES = 20;
export const MAX_PDF_BYTES = 50 * 1024 * 1024;
export const MAX_IMAGE_BYTES = 20 * 1024 * 1024;
/** Границы сервера: `ParseRequest`, `RequestText`, `MAX_REQUESTS_PER_CALL`. */
export const PARSE_TEXT_MAX = 2000;
export const REQUEST_TEXT_MAX = 500;
export const MAX_REQUESTS_PER_CALL = 30;

type Money = (kopecks: number | null | undefined) => string;
type Plural = (count: number, one: string, few: string, many: string) => string;

// ---------------------------------------------------------------------------
// Бюджет
// ---------------------------------------------------------------------------

/** Ввод бюджета: только цифры, разряды через пробел. */
export function formatBudgetInput(raw: string): string {
  const digits = raw.replace(/\D/g, "").replace(/^0+(?=\d)/, "");
  return digits.replace(/\B(?=(\d{3})+$)/g, " ");
}

export function budgetToKopecks(raw: string): number | null {
  const digits = raw.replace(/\D/g, "");
  return digits ? Number(digits) * 100 : null;
}

export function kopecksToBudget(kopecks: number | null | undefined): string {
  return kopecks ? formatBudgetInput(String(Math.round(kopecks / 100))) : "";
}

// ---------------------------------------------------------------------------
// Заявки: разбор текста и отправка
// ---------------------------------------------------------------------------

/**
 * Заявка до сохранения: в мастере и в блоке «добавить ещё». `aiCategoryId` —
 * что предложил разбор: по нему видно, менял ли дизайнер категорию.
 */
export type DraftRequest = {
  key: number;
  text: string;
  categoryId: number | null;
  categoryName: string | null;
  companiesCount: number | null;
  aiCategoryId: number | null;
};

type Parsed = {
  text: string;
  category_id: number | null;
  category_name: string | null;
  companies_count: number | null;
};

export function draftsFromParse(parsed: Parsed[], firstKey: number): DraftRequest[] {
  return parsed.map((request, index) => ({
    key: firstKey + index,
    text: request.text,
    categoryId: request.category_id,
    categoryName: request.category_name,
    companiesCount: request.companies_count,
    aiCategoryId: request.category_id,
  }));
}

export function emptyDraft(key: number): DraftRequest {
  return { key, text: "", categoryId: null, categoryName: null, companiesCount: null, aiCategoryId: null };
}

export type RequestBody = {
  text: string;
  category_id: number | null;
  category_source?: "ai" | "designer";
};

/**
 * Заявки к отправке: пустые строки и строки без категории не уходят — сервер их не
 * примет, а заявку без категории не увидит ни одна компания. Что без категории, мастер
 * спрашивает до отправки (`uncategorized`). Нетронутая категория разбора идёт как
 * `ai`, выбранная дизайнером как `designer`.
 */
export function requestInputs(drafts: DraftRequest[]): RequestBody[] {
  return drafts.flatMap((draft): RequestBody[] => {
    const text = draft.text.trim();
    if (!text || draft.categoryId === null) return [];
    return [
      {
        text,
        category_id: draft.categoryId,
        category_source: draft.categoryId === draft.aiCategoryId ? ("ai" as const) : ("designer" as const),
      },
    ];
  });
}

/** Заполненные заявки, которым разбор не дал категорию и дизайнер её не выбрал. */
export function uncategorized(drafts: DraftRequest[]): DraftRequest[] {
  return drafts.filter((draft) => draft.text.trim() && draft.categoryId === null);
}

/** Почему заявки нельзя отправить; `null` — можно (без категории — спросим отдельно). */
export function requestsRefusal(drafts: DraftRequest[]): string | null {
  const filled = drafts.filter((draft) => draft.text.trim());
  if (filled.length === 0) return "Добавьте хотя бы одну заявку";
  if (filled.some((d) => d.text.trim().length > REQUEST_TEXT_MAX))
    return "Разделите длинную заявку на отдельные товары: не больше 500 знаков в каждой";
  if (filled.length > MAX_REQUESTS_PER_CALL) return `Не больше ${MAX_REQUESTS_PER_CALL} заявок за раз`;
  return null;
}

// ---------------------------------------------------------------------------
// Заявки проекта
// ---------------------------------------------------------------------------

export type RequestState = "closed" | "determining" | "need_category" | "ready";

type StatefulRequest = {
  is_closed: boolean;
  category_id: number | null;
  category_source: "pending" | "ai" | "designer" | "failed";
};

export function requestState(request: StatefulRequest): RequestState {
  if (request.is_closed) return "closed";
  // Категорию могли снять при новом тексте: `pending` важнее старого id.
  if (request.category_source === "pending") return "determining";
  if (request.category_source === "failed" || request.category_id === null) return "need_category";
  return "ready";
}

/** Открытые сверху, закрытые ниже; внутри порядок сервера. */
export function sortRequests<T extends { is_closed: boolean }>(requests: T[]): T[] {
  return [...requests].sort((a, b) => Number(a.is_closed) - Number(b.is_closed));
}

/** «5 заявок», а если часть закрыта — «3 из 5 открыто». */
export function requestsLine(total: number, open: number, plural: Plural): string {
  if (total === 0) return "нет заявок";
  if (open < total) return `${open} из ${total} открыто`;
  return plural(total, "заявка", "заявки", "заявок");
}

/**
 * Строка под названием проекта: «Видят 14 компаний · открыли 3». Компании здесь
 * подлежащее, поэтому именительный падеж: «видит 1 компания».
 * `null`: категорий ещё нет, считать некого.
 */
export function audienceLine(companies: number | null, opened: number, plural: Plural): string | null {
  if (companies === null) return null;
  if (companies === 0) return "Пока нет подходящих компаний";
  const verb = companies % 10 === 1 && companies % 100 !== 11 ? "Видит" : "Видят";
  const seen = `${verb} ${plural(companies, "компания", "компании", "компаний")}`;
  if (opened <= 0) return seen;
  return `${seen} · ${opened % 10 === 1 && opened % 100 !== 11 ? "открыла" : "открыли"} ${opened}`;
}

// ---------------------------------------------------------------------------
// Детали проекта
// ---------------------------------------------------------------------------

export type ContactMode = "designer" | "client";

/** Необязательное о проекте: в мастере свёрнуто, на странице проекта правится в окне. */
export type DetailsForm = {
  cityId: string;
  budget: string;
  deadline: string;
  note: string;
  clientName: string;
  clientPhone: string;
};

export const EMPTY_DETAILS: DetailsForm = {
  cityId: "",
  budget: "",
  deadline: "",
  note: "",
  clientName: "",
  clientPhone: "",
};

export function detailsBody(form: DetailsForm) {
  return {
    city_id: form.cityId ? Number(form.cityId) : null,
    budget_kopecks: budgetToKopecks(form.budget),
    deadline: form.deadline || null,
    client_note: form.note.trim() || null,
    client_name: form.clientName.trim() || null,
    client_phone: form.clientPhone.trim() || null,
  };
}

type ProjectDetails = {
  title: string;
  city_id: number | null;
  budget_kopecks: number | null;
  deadline: string | null;
  client_note: string | null;
  client_name: string | null;
  client_phone: string | null;
};

export function detailsOfProject(project: ProjectDetails): DetailsForm {
  return {
    cityId: project.city_id === null ? "" : String(project.city_id),
    budget: kopecksToBudget(project.budget_kopecks),
    deadline: project.deadline ?? "",
    note: project.client_note ?? "",
    clientName: project.client_name ?? "",
    clientPhone: project.client_phone ?? "",
  };
}

/** Что отправить в `PATCH` проекта: только изменившееся. Пустое название не уходит. */
export function projectPatch(
  project: ProjectDetails,
  title: string,
  form: DetailsForm,
): Record<string, unknown> {
  const patch: Record<string, unknown> = {};
  const named = title.trim();
  if (named && named !== project.title) patch.title = named;
  const body = detailsBody(form);
  for (const key of Object.keys(body) as (keyof typeof body)[]) {
    if (body[key] !== (project[key] ?? null)) patch[key] = body[key];
  }
  return patch;
}

/** Что из необязательного заполнено, одной строкой: подпись свёрнутого блока мастера. */
export function detailsSummary(
  form: DetailsForm,
  cityName: string | null,
  money: Money,
  thisYear: number,
): string | null {
  const budget = budgetToKopecks(form.budget);
  const parts = [
    cityName,
    budget ? `до ${money(budget)}` : null,
    form.deadline ? `к ${deadlineLabel(form.deadline, thisYear)}` : null,
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : null;
}

// ---------------------------------------------------------------------------
// Файлы
// ---------------------------------------------------------------------------

export function fileRefusal(
  file: { name: string; type: string; size: number },
  already: number,
  limit: number = MAX_PROJECT_FILES,
  where: string = "в проекте",
): string | null {
  if (already >= limit) return `Не больше ${limit} файлов ${where}`;
  if (isPdf(file)) return file.size > MAX_PDF_BYTES ? "PDF не больше 50 МБ" : null;
  if (!/\.(jpe?g|png|webp|heic|heif)$/i.test(file.name) && !file.type.startsWith("image/")) {
    return "Подойдут JPG, PNG, WebP, HEIC и PDF";
  }
  return file.size > MAX_IMAGE_BYTES ? "Фото не больше 20 МБ" : null;
}

export function isPdf(file: { name: string; type: string }): boolean {
  return file.type === "application/pdf" || /\.pdf$/i.test(file.name);
}

// ---------------------------------------------------------------------------
// Категории
// ---------------------------------------------------------------------------

/** Сверху текущая, затем те, где есть кому ответить: категория без компаний бесполезна. */
export function orderCategories<T extends { id: number; companies_count: number }>(
  categories: T[],
  selectedId: number | null,
): T[] {
  const rank = (category: T) =>
    category.id === selectedId ? 0 : category.companies_count > 0 ? 1 : 2;
  return [...categories].sort((a, b) => rank(a) - rank(b));
}

export function filterCategories<T extends { path: string }>(categories: T[], query: string): T[] {
  const needle = query.trim().toLowerCase();
  if (!needle) return categories;
  return categories.filter((category) => category.path.toLowerCase().includes(needle));
}

// ---------------------------------------------------------------------------
// Даты
// ---------------------------------------------------------------------------

const MONTHS = [
  "января",
  "февраля",
  "марта",
  "апреля",
  "мая",
  "июня",
  "июля",
  "августа",
  "сентября",
  "октября",
  "ноября",
  "декабря",
];

/** Дата без часового пояса: разбор через `Date` за Уралом дал бы соседний день. */
export function deadlineLabel(iso: string, thisYear: number): string {
  const [year, month, day] = iso.split("-").map(Number);
  const text = `${day} ${MONTHS[month - 1]}`;
  return year === thisYear ? text : `${text} ${year}`;
}

/**
 * Когда это было, словами: «сегодня», «вчера», «5 дней назад», а дальше недели —
 * число месяца. Дизайнер сравнивает предложения днями, и «пришло вчера» —
 * главное, что отличает карточки; точное время ему ни к чему.
 */
export function agoLabel(iso: string, now: Date = new Date()): string {
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return "";
  const dayOf = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const days = Math.round((dayOf(now) - dayOf(then)) / 86_400_000);
  if (days <= 0) return "сегодня";
  if (days === 1) return "вчера";
  if (days <= 7) {
    const mod10 = days % 10;
    const word = mod10 >= 2 && mod10 <= 4 ? "дня" : "дней";
    return `${days} ${word} назад`;
  }
  const text = `${then.getDate()} ${MONTHS[then.getMonth()]}`;
  return then.getFullYear() === now.getFullYear() ? text : `${text} ${then.getFullYear()}`;
}

/** Когда предложение пришло и, если компания его правила, когда последний раз. */
export function offerDates(
  offer: { created_at: string; updated_at: string; changes_count: number },
  now: Date = new Date(),
): { arrived: string; changed: string | null } {
  return {
    arrived: agoLabel(offer.created_at, now),
    changed: offer.changes_count > 0 ? agoLabel(offer.updated_at, now) : null,
  };
}

// ---------------------------------------------------------------------------
// Предложение
// ---------------------------------------------------------------------------

type Discount = { discount_kind: "percent" | "amount" | null; discount_value: number | null };

export function discountText(item: Discount, money: Money): string | null {
  if (!item.discount_kind || !item.discount_value) return null;
  return item.discount_kind === "percent" ? `${item.discount_value}%` : money(item.discount_value);
}

export function rewardText(
  kind: "percent" | "amount" | null,
  value: number | null,
  money: Money,
): string | null {
  if (!kind || !value) return null;
  return kind === "percent" ? `${value}% от выручки` : money(value);
}

/**
 * На сколько цена выше бюджета (с количеством, если оно известно). Нужна админке:
 * у дизайнера бюджет дан на весь проект, и с ценой одного товара его не сравнить.
 * `null`: не выше или сравнивать не с чем, ноль здесь читался бы как ответ.
 */
export function overBudget(
  finalPrice: number | null,
  quantityValue: number | null,
  budget: number | null,
): number | null {
  if (finalPrice === null || !budget) return null;
  const over = Math.round(finalPrice * (quantityValue ?? 1)) - budget;
  return over > 0 ? over : null;
}

type PriceRevision = Discount & { final_price_kopecks: number | null };

export type PriceChange = { dir: "up" | "down"; text: string };

/** Строка изменения цены из `previous`. Цена та же (сменился только вид скидки): молчим. */
export function priceChange(
  item: PriceRevision,
  previous: PriceRevision | null,
  money: Money,
): PriceChange | null {
  if (!previous) return null;
  const before = previous.final_price_kopecks;
  const after = item.final_price_kopecks;
  if (before === null || after === null || before === after) return null;
  const was = money(before);
  if (after > before) {
    return {
      dir: "up",
      text: previous.discount_kind && !item.discount_kind ? `Было ${was}, компания убрала скидку` : `Цена выросла, было ${was}`,
    };
  }
  return {
    dir: "down",
    text: !previous.discount_kind && item.discount_kind ? `Было ${was}, компания дала скидку` : `Цена снизилась, было ${was}`,
  };
}

type SortableOffer = { status: "sent" | "rejected" | "accepted"; is_new: boolean };

export type OfferGroup = "new" | "seen" | "chosen" | "rejected";

export const OFFER_GROUP_TITLES: Record<OfferGroup, string> = {
  new: "Новые",
  seen: "Просмотренные",
  chosen: "Выбранное",
  rejected: "Отклонённые",
};

const GROUP_ORDER: OfferGroup[] = ["new", "seen", "chosen", "rejected"];

/** Группа предложения на экране проекта; «новое» — и то, что пометил экран (`collectNew`). */
export function offerGroup<T extends SortableOffer>(offer: T, newIds?: Set<unknown>): OfferGroup {
  if (offer.status === "accepted") return "chosen";
  if (offer.status === "rejected") return "rejected";
  const fresh = offer.is_new || newIds?.has((offer as unknown as { id: unknown }).id);
  return fresh ? "new" : "seen";
}

/**
 * Новые сверху, за ними просмотренные, внизу выбранное и отклонённые: решать надо по тем,
 * что пришли. Внутри группы порядок сервера (свежие правки выше).
 */
export function sortOffers<T extends SortableOffer>(offers: T[], newIds?: Set<unknown>): T[] {
  const rank = (offer: T) => GROUP_ORDER.indexOf(offerGroup(offer, newIds));
  return [...offers].sort((a, b) => rank(a) - rank(b));
}

/**
 * Какие предложения показывать новыми. Сервер считает `is_new` по отметке до этого
 * открытия, а любое чтение её двигает: перечитывание по сигналу гасило бы пометку
 * у человека на глазах. Пока экран открыт, она остаётся.
 */
export function collectNew(known: Set<number>, offers: { id: number; is_new: boolean }[]): Set<number> {
  const next = new Set(known);
  for (const offer of offers) if (offer.is_new) next.add(offer.id);
  return next;
}

// ---------------------------------------------------------------------------
// Предложения по заявкам и выбранное
// ---------------------------------------------------------------------------

/**
 * Сумма предложения: цены товаров со скидкой. `from` — точной суммы нет: у товара
 * цена «от» или по запросу. `null` — цен нет вовсе.
 */
export function offerTotal(
  items: { final_price_kopecks: number | null; price_from: boolean }[],
): { kopecks: number; from: boolean } | null {
  const priced = items.filter((item) => item.final_price_kopecks !== null);
  if (priced.length === 0) return null;
  return {
    kopecks: priced.reduce((sum, item) => sum + (item.final_price_kopecks ?? 0), 0),
    from: priced.length < items.length || priced.some((item) => item.price_from),
  };
}

/** Цена товара в строке: «от 4 500 ₽», а без цены — «Цена по запросу». */
export function itemPriceText(
  item: { final_price_kopecks: number | null; price_from: boolean },
  money: Money,
): string {
  if (item.final_price_kopecks === null) return "Цена по запросу";
  return `${item.price_from ? "от " : ""}${money(item.final_price_kopecks)}`;
}

export function offerTotalText(
  items: { final_price_kopecks: number | null; price_from: boolean }[],
  money: Money,
): string | null {
  const total = offerTotal(items);
  return total ? `${total.from ? "от " : ""}${money(total.kopecks)}` : null;
}

// ---------------------------------------------------------------------------
// История предложения
// ---------------------------------------------------------------------------

type RevisionItem = Discount & {
  name: string | null;
  price_kopecks: number | null;
  final_price_kopecks: number | null;
  /** Цена своей заявки «от»; в старых ревизиях ключа нет. */
  price_from?: boolean;
};

type RevisionReward = { kind: "percent" | "amount"; value: number };

export type RevisionChangeType =
  | "item_added"
  | "item_removed"
  | "item_changed"
  | "item_details_changed"
  | "reward_changed"
  | "delivery_terms_changed"
  | "service_terms_changed"
  | "terms_changed"
  | "delivery_date_changed";

export type RevisionChange = {
  type: RevisionChangeType;
  before: RevisionItem | RevisionReward | string | null;
  after: RevisionItem | RevisionReward | string | null;
};

export type RevisionKind = "sent" | "updated" | "withdrawn";

export type ChangeLine = { heading: string; was: string | null; now: string | null };

function itemPrice(item: RevisionItem, money: Money): string {
  if (item.final_price_kopecks === null) return "Цена по запросу";
  const final = `${item.price_from ? "от " : ""}${money(item.final_price_kopecks)}`;
  const discount = discountText(item, money);
  // Итог и откуда он: «4 500 ₽ (5 000 ₽ − 10%)». «4 500 ₽ со скидкой 10%» читалось как
  // «из 4 500 ещё вычтут 10%».
  return discount && item.price_kopecks !== null
    ? `${final} (${money(item.price_kopecks)} − ${discount})`
    : final;
}

function rewardOf(value: RevisionChange["before"], money: Money): string | null {
  if (!value || typeof value === "string" || !("kind" in value)) return null;
  return rewardText(value.kind, value.value, money);
}

function termsOf(value: RevisionChange["before"]): string | null {
  return typeof value === "string" ? value : null;
}

function asItem(value: RevisionChange["before"]): RevisionItem | null {
  return value && typeof value !== "string" && !("kind" in value) ? value : null;
}

/** Одно изменение ревизии словами: «было» зачёркнуто, «стало» под ним. */
export function changeLine(
  change: RevisionChange,
  money: Money,
  thisYear: number = new Date().getFullYear(),
): ChangeLine {
  const before = asItem(change.before);
  const after = asItem(change.after);
  switch (change.type) {
    case "item_added":
      return { heading: `Добавлен: ${after?.name ?? "товар"}`, was: null, now: after ? itemPrice(after, money) : null };
    case "item_removed":
      return { heading: `Убран: ${before?.name ?? "товар"}`, was: before ? itemPrice(before, money) : null, now: null };
    case "item_changed":
      return {
        heading: after?.name ?? before?.name ?? "Товар",
        was: before ? itemPrice(before, money) : null,
        now: after ? itemPrice(after, money) : null,
      };
    case "item_details_changed":
      return {
        heading: after?.name ?? before?.name ?? "Товар",
        was: null,
        now: "Изменились описание или файлы",
      };
    case "reward_changed":
      return {
        heading: "Вознаграждение вам",
        was: rewardOf(change.before, money) ?? "нет",
        now: rewardOf(change.after, money) ?? "нет",
      };
    case "terms_changed":
      return { heading: "Условия изменились", was: termsOf(change.before), now: termsOf(change.after) };
    case "delivery_date_changed": {
      const date = (value: RevisionChange["before"]) =>
        typeof value === "string" ? deadlineLabel(value, thisYear) : "не указан";
      return { heading: "Срок поставки", was: date(change.before), now: date(change.after) };
    }
    case "delivery_terms_changed":
      return { heading: "Доставка", was: termsOf(change.before) ?? "Не указана", now: termsOf(change.after) ?? "Не указана" };
    case "service_terms_changed":
      return { heading: "Сервис", was: termsOf(change.before) ?? "Не указан", now: termsOf(change.after) ?? "Не указан" };
  }
}

/** Условия предложения одним текстом: `terms`, а у старых предложений склейка прежних полей. */
export function offerTermsText(offer: {
  terms: string | null;
  delivery_terms: string | null;
  service_terms: string | null;
  comment: string | null;
}): string | null {
  if (offer.terms?.trim()) return offer.terms.trim();
  const parts = [offer.delivery_terms, offer.service_terms, offer.comment]
    .map((part) => part?.trim())
    .filter((part): part is string => Boolean(part));
  return parts.length ? parts.join("\n") : null;
}

/** Заголовок ревизии. Самая старая в списке последняя: только она первая отправка. */
export function revisionTitle(kind: RevisionKind, isOldest: boolean): string {
  if (kind === "withdrawn") return "Компания сняла предложение";
  if (kind === "updated") return "Предложение изменено";
  return isOldest ? "Компания отправила предложение" : "Компания отправила предложение снова";
}


/** Снимок состава списка: смена текста или категории требует новой проверки. */
export function reviewFingerprint(drafts: DraftRequest[]): string {
  return JSON.stringify(drafts.filter((d) => d.text.trim()).map((d) => [
    d.text.trim().replace(/\s+/g, " "), d.categoryId,
    d.categoryId === d.aiCategoryId ? "ai" : "designer",
  ]));
}

/** Разбор не должен стирать ручной выбор у неизменённой заявки. */
export function reviewedDrafts(parsed: Parsed[], originals: DraftRequest[], firstKey: number): DraftRequest[] {
  return draftsFromParse(parsed, firstKey).map((draft) => {
    const same = originals.find((d) => d.text.trim().replace(/\s+/g, " ") === draft.text && d.categoryId === draft.categoryId);
    return same ? { ...draft, aiCategoryId: same.aiCategoryId } : draft;
  });
}
