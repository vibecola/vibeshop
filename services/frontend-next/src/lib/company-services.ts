/**
 * Услуги компании — типы, запросы и подписи, общие кабинету и админке.
 *
 * Выезд дизайнера, замер, ремонт под ключ раньше попадали в каталог товарами
 * за 1 ₽: у товара цена обязательна для публикации. Услуга — не товар, у неё
 * формат цены («бесплатно», «от», «по запросу»), условия, сроки, гарантия,
 * «что входит» и «как проходит», и в приложении у неё свой экран.
 *
 * Устроено как товары: список с поиском (`ServicesList`) и страница одной
 * услуги (`ServiceEditor`), которая сохраняется сама по себе.
 *
 * Типы держатся в синхроне с `app/models/company_services.py` на api-server:
 * поле, помеченное там `| None`, обязано быть `| null` здесь. Подписи типов,
 * форматов и единиц и все лимиты НЕ дублируются: их отдаёт
 * `GET /company-services/meta`, и вторая раскладка в React разошлась бы с
 * первой.
 *
 * Дизайн: api-server/docs/plans/2026-09-25-company-services-design.md.
 */

import type { EditorPhoto } from "@/components/product/PhotoUploader";
import { kept } from "@/lib/pending-delete";

import { apiFetch } from "./auth-client";
import type { CompanyScope } from "./company-profile";

export type ServiceKind =
  | "consultation"
  | "measurement"
  | "design"
  | "tailoring"
  | "installation"
  | "repair"
  | "landscaping"
  | "other";

export type ServicePriceType = "free" | "fixed" | "from" | "on_request";

export type ServiceUnit = "visit" | "sqm" | "meter" | "hour" | "piece" | "object" | "project";

export type ServiceImage = { url: string; thumbnail_url: string };

export type CompanyService = {
  id: number;
  company_id: number;
  kind: ServiceKind;
  name: string;
  description: string | null;
  price_type: ServicePriceType;
  price_rub: number | null;
  unit: ServiceUnit | null;
  price_note: string | null;
  images: ServiceImage[];
  duration: string | null;
  lead_time: string | null;
  area: string | null;
  warranty_months: number | null;
  included: string[];
  steps: string[];
  /** Черновик (`false`) видит только компания; в приложении — опубликованные. */
  is_published: boolean;
  /** Только эти города; `null` — как у компании. */
  city_ids: number[] | null;
  /** Оказывается дистанционно — доступна в любом городе. */
  is_online: boolean;
  position: number;
  created_at: string;
  updated_at: string;
};

/** Тело `POST …/services` и `PUT …/services/{id}`: услуга целиком. */
export type ServicePayload = {
  kind: ServiceKind;
  name: string;
  description: string | null;
  price_type: ServicePriceType;
  price_rub: number | null;
  unit: ServiceUnit | null;
  price_note: string | null;
  images: ServiceImage[];
  duration: string | null;
  lead_time: string | null;
  area: string | null;
  warranty_months: number | null;
  included: string[];
  steps: string[];
  is_published: boolean;
  city_ids: number[] | null;
  is_online: boolean;
};

/**
 * Состояние формы. Числа строками, как в редакторе товара: `<input>` с
 * числом в состоянии теряет промежуточный ввод («1» → «15» → «150»).
 * Фото — в формате `PhotoUploader`: новый файл с blob-адресом уезжает на
 * сервер при выборе (`uploaded`), с услугой его адреса уходят при
 * сохранении; удалённые остаются серыми до него же.
 */
export type ServiceForm = {
  kind: ServiceKind;
  name: string;
  description: string;
  price_type: ServicePriceType;
  price: string;
  unit: ServiceUnit | "";
  price_note: string;
  photos: EditorPhoto[];
  duration: string;
  lead_time: string;
  area: string;
  warranty: string;
  included: string[];
  steps: string[];
  /** «Только в некоторых городах» включено; иначе — города компании. */
  limit_cities: boolean;
  city_ids: number[];
  is_online: boolean;
};

/** `hint` — вторая строка в выпадающем списке; сервер отдаёт её у типов услуг. */
export type Option<T extends string = string> = { value: T; title: string; hint?: string };

export type ServicesMeta = {
  max_services: number;
  name_max: number;
  description_max: number;
  max_photos: number;
  price_note_max: number;
  duration_max: number;
  lead_time_max: number;
  area_max: number;
  warranty_max_months: number;
  included_max: number;
  included_item_max: number;
  steps_max: number;
  step_item_max: number;
  max_cities: number;
  kinds: Option<ServiceKind>[];
  price_types: Option<ServicePriceType>[];
  units: Option<ServiceUnit>[];
};

/** Умолчания на случай, если справочник не приехал: те же числа, что на сервере. */
export const FALLBACK_META: ServicesMeta = {
  max_services: 20,
  name_max: 120,
  description_max: 600,
  max_photos: 8,
  price_note_max: 200,
  duration_max: 80,
  lead_time_max: 80,
  area_max: 120,
  warranty_max_months: 120,
  included_max: 10,
  included_item_max: 120,
  steps_max: 8,
  step_item_max: 80,
  max_cities: 50,
  kinds: [{ value: "other", title: "Другое" }],
  price_types: [
    { value: "free", title: "Бесплатно" },
    { value: "fixed", title: "Фиксированная цена" },
    { value: "from", title: "Цена от" },
    { value: "on_request", title: "Цена по запросу" },
  ],
  units: [],
};

/* ─── Адреса ─────────────────────────────────────────────────────────────── */

export function servicesUrl(scope: CompanyScope): string {
  return `/api/companies/${scope}/services`;
}

/** Где в интерфейсе живёт список: кабинет или карточка компании в админке. */
export function servicesPage(scope: CompanyScope): string {
  return scope === "me" ? "/services" : `/admin/companies/${scope}/services`;
}

/* ─── Запросы ────────────────────────────────────────────────────────────── */

export async function loadServicesMeta(): Promise<ServicesMeta | null> {
  const response = await apiFetch("/api/company-services/meta");
  if (!response || !response.ok) return null;
  return { ...FALLBACK_META, ...((await response.json()) as Partial<ServicesMeta>) };
}

export async function loadServices(scope: CompanyScope): Promise<CompanyService[] | null> {
  const response = await apiFetch(servicesUrl(scope));
  if (!response || !response.ok) return null;
  return (await response.json()) as CompanyService[];
}

/** `null` — сервер не ответил; `"missing"` — такой услуги у компании нет. */
export async function loadService(
  scope: CompanyScope,
  id: number,
): Promise<CompanyService | "missing" | null> {
  const response = await apiFetch(`${servicesUrl(scope)}/${id}`);
  if (response?.status === 404) return "missing";
  if (!response || !response.ok) return null;
  return (await response.json()) as CompanyService;
}

export function createService(scope: CompanyScope, payload: ServicePayload) {
  return apiFetch(servicesUrl(scope), { method: "POST", body: payload });
}

export function updateService(scope: CompanyScope, id: number, payload: ServicePayload) {
  return apiFetch(`${servicesUrl(scope)}/${id}`, { method: "PUT", body: payload });
}

export function deleteService(scope: CompanyScope, id: number) {
  return apiFetch(`${servicesUrl(scope)}/${id}`, { method: "DELETE" });
}

export function uploadServiceImage(scope: CompanyScope, file: File) {
  const formData = new FormData();
  formData.append("file", file);
  return apiFetch(`${servicesUrl(scope)}/images`, { method: "POST", formData });
}

/* ─── Форма ──────────────────────────────────────────────────────────────── */

/** Число есть только у «фиксированной» и «от». */
export function isPriced(priceType: ServicePriceType): boolean {
  return priceType === "fixed" || priceType === "from";
}

export function emptyForm(): ServiceForm {
  return {
    kind: "other",
    name: "",
    description: "",
    price_type: "on_request",
    price: "",
    unit: "",
    price_note: "",
    photos: [],
    duration: "",
    lead_time: "",
    area: "",
    warranty: "",
    included: [],
    steps: [],
    limit_cities: false,
    city_ids: [],
    is_online: false,
  };
}

/**
 * Форма из услуги. В плитке фото — превью; пара «оригинал + превью» для
 * сохранения восстанавливается по нему же (`ServiceEditor`).
 */
export function formFromService(service: CompanyService): ServiceForm {
  return {
    kind: service.kind,
    name: service.name,
    description: service.description ?? "",
    price_type: service.price_type,
    price: service.price_rub === null ? "" : String(service.price_rub),
    unit: service.unit ?? "",
    price_note: service.price_note ?? "",
    photos: service.images.map((image) => ({ url: image.thumbnail_url || image.url })),
    duration: service.duration ?? "",
    lead_time: service.lead_time ?? "",
    area: service.area ?? "",
    warranty: service.warranty_months === null ? "" : String(service.warranty_months),
    included: [...service.included],
    steps: [...service.steps],
    limit_cities: service.city_ids !== null,
    city_ids: [...(service.city_ids ?? [])],
    is_online: service.is_online,
  };
}

function textOrNull(value: string): string | null {
  return value.trim() || null;
}

function positiveInt(value: string): number | null {
  const number = Number.parseInt(value, 10);
  return Number.isFinite(number) && number > 0 ? number : null;
}

/**
 * Тело запроса из формы. `images` — фото уже на сервере, в порядке формы:
 * новые файлы к этому моменту загружены. Публикация — не поле формы, а выбор
 * кнопки («В черновик» / «Опубликовать»), как у товара.
 */
export function payloadFromForm(
  form: ServiceForm,
  images: ServiceImage[],
  publish: boolean,
): ServicePayload {
  const priced = isPriced(form.price_type);
  return {
    kind: form.kind,
    name: form.name.trim(),
    description: textOrNull(form.description),
    price_type: form.price_type,
    price_rub: priced ? positiveInt(form.price) : null,
    unit: priced && form.unit ? form.unit : null,
    price_note: textOrNull(form.price_note),
    images,
    duration: textOrNull(form.duration),
    lead_time: textOrNull(form.lead_time),
    area: textOrNull(form.area),
    warranty_months: positiveInt(form.warranty),
    included: form.included.map((item) => item.trim()).filter(Boolean),
    steps: form.steps.map((item) => item.trim()).filter(Boolean),
    is_published: publish,
    // Пустой выбор — «как у компании», а не «нигде»: для «нигде» есть черновик.
    city_ids: form.limit_cities && form.city_ids.length ? form.city_ids : null,
    is_online: form.is_online,
  };
}

/**
 * Подпись формы для «есть несохранённые изменения» — сравнение с тем, что на
 * сервере, а не флаг: флаг расходится с правдой на первой же отменённой
 * руками правке. Фото сравниваются по адресам живых плиток и их порядку.
 */
export function formSignature(form: ServiceForm): string {
  return JSON.stringify({
    ...payloadFromForm(form, [], false),
    photos: kept(form.photos).map((photo) => photo.url),
  });
}

/** Что не даст сохранить. Текст — первая найденная беда, в порядке полей. */
export function validateForm(form: ServiceForm, meta: ServicesMeta): string | null {
  const name = form.name.trim();
  if (!name) return "Укажите название услуги.";
  if (name.length > meta.name_max) return `Название длиннее ${meta.name_max} символов.`;
  if (isPriced(form.price_type) && positiveInt(form.price) === null) {
    return "Укажите цену или выберите «Бесплатно» либо «Цена по запросу».";
  }
  const warranty = form.warranty.trim();
  if (warranty) {
    const months = positiveInt(warranty);
    if (months === null || months > meta.warranty_max_months) {
      return `Гарантия: от 1 до ${meta.warranty_max_months} месяцев.`;
    }
  }
  if (form.limit_cities && form.city_ids.length === 0) {
    return "Отметьте хотя бы один город или выберите «Во всех городах компании».";
  }
  if (form.description.trim().length > meta.description_max) {
    return `Описание длиннее ${meta.description_max} символов.`;
  }
  return null;
}

/* ─── Подписи ────────────────────────────────────────────────────────────── */

export function rub(value: number): string {
  // Неразрывный пробел между разрядами и перед знаком: цена не рвётся на две строки.
  return `${value.toLocaleString("ru-RU").replace(/\s/g, " ")} ₽`;
}

/**
 * «Бесплатно», «от 1 500 ₽ за выезд», «3 000 ₽», «Цена по запросу» — то же
 * правило, что `service_price_label` на сервере и в контракте приложения.
 */
export function priceLabel(
  price: { price_type: ServicePriceType; price_rub: number | null; unit: ServiceUnit | null },
  meta: ServicesMeta,
): string {
  if (price.price_type === "free") return "Бесплатно";
  if (price.price_type === "on_request" || !price.price_rub) return "Цена по запросу";
  const base = price.price_type === "from" ? `от ${rub(price.price_rub)}` : rub(price.price_rub);
  const unit = price.unit ? meta.units.find((item) => item.value === price.unit)?.title : null;
  return unit ? `${base} ${unit}` : base;
}

export function formPriceLabel(form: ServiceForm, meta: ServicesMeta): string {
  const priced = isPriced(form.price_type);
  return priceLabel(
    {
      price_type: form.price_type,
      price_rub: priced ? positiveInt(form.price) : null,
      unit: priced && form.unit ? form.unit : null,
    },
    meta,
  );
}

export function unitTitle(unit: ServiceUnit | null, meta: ServicesMeta): string | null {
  if (!unit) return null;
  return meta.units.find((item) => item.value === unit)?.title ?? null;
}

export function kindTitle(kind: string, meta: ServicesMeta): string {
  return meta.kinds.find((item) => item.value === kind)?.title ?? "Другое";
}
