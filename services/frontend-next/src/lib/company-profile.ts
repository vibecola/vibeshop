/**
 * Профиль компании — типы и запросы, общие кабинету и админке.
 *
 * Один и тот же экран открывают двое: компания на /profile и администратор на
 * /admin/companies/{id}. Различаются они адресом ручек (`me` против номера) и
 * тремя блоками вокруг формы — верификацией, учётной записью и письмами о
 * заказах. Всё остальное совпадает до подписей полей, и вторая копия
 * разъехалась бы с первой на первой же правке лимита: счётчик в кабинете
 * обещал бы 200 символов там, где сервер принимает 50, — ровно та беда, из-за
 * которой лимиты ниже считаются по api-server, а не по старому шаблону.
 *
 * Модель сохранения сохранена от оригинала, и она неоднородна намеренно:
 *
 *  • города, «по всей России» и точки продаж уходят в API сразу — точка не
 *    может быть создана «на потом», сервер выводит её город из координат и
 *    возвращает готовую запись, а телефоны привязываются к её id;
 *  • название, описания, логотип, публичность, письма о заказах, график,
 *    контакты и телефоны копятся до кнопки «Сохранить».
 *
 * Типы держатся в синхроне с `CompanyResponse` из
 * api-server/app/models/companies.py: поле, помеченное там `| None`, обязано
 * быть `| null` здесь, иначе пустое значение молча превратится в осмысленное.
 */

import { apiFetch, errorFrom } from "./auth-client";
import { readSuggested, type Suggested } from "./suggest";
import type { City } from "./cities";
import type { Contact } from "./contacts";

export const MAX_CONTACTS = 10;
export const MAX_CITIES = 20;
export const MAX_BRANCHES = 50;
export const MAX_PHONES = 30;

/**
 * Пределы полей — те же числа, что стоят в `CompanyUpdate` на api-server.
 *
 * В Jinja-версии счётчики показывали 200 и 300, а сервер принимал 50 и 500:
 * админ, набравший длинное название, получал 422 с текстом на английском и
 * никакого объяснения. Считаем по серверу — счётчик должен обещать ровно то,
 * что будет принято.
 */
export const NAME_MAX = 50;
export const ABOUT_MAX = 500;
export const DESCRIPTION_MAX = 1000;

/**
 * Города переехали в `lib/cities.ts`: их спрашивает и профиль специалиста, а
 * адрес ручки, записанный в двух файлах, расходится ровно при его смене.
 * Реэкспорт оставлен, чтобы девять здешних импортов не менялись из-за переезда.
 */
export { loadCities, type City } from "./cities";

export type Branch = {
  id: number;
  company_id: number;
  city_id: number | null;
  city_name: string | null;
  name: string | null;
  address: string | null;
  address_lat: number | null;
  address_lon: number | null;
};

export type Phone = {
  value: string;
  name: string | null;
  branch_id: number | null;
  city_id: number | null;
};

/** Телефон в форме: `uid` живёт только в браузере, серверу не уезжает. */
export type PhoneRow = Phone & { uid: string };

export type AddressSuggestion = {
  value: string;
  lat: number | null;
  lon: number | null;
};

/**
 * Карточка компании, какой её отдают `/api/companies/me` и
 * `/api/companies/{id}/admin`.
 *
 * Тип один на оба ответа, хотя три поля кабинету не приезжают вовсе: `login`,
 * `login_email` и `ref_token` `CompanyResponse` выбирает только админу (см.
 * `get_by_id` в repositories/companies.py). Все три уже объявлены `| null`, то
 * есть «не пришло» здесь и так законное значение, а второй тип ради них
 * означал бы два имени у одной сущности.
 */
export type CompanyProfile = {
  id: number;
  user_id: number;
  name: string;
  about: string | null;
  description: string | null;
  logo: string | null;
  logo_thumbnail: string | null;
  is_published: boolean;
  is_verified: boolean;
  is_nationwide: boolean;
  order_email_notifications: boolean;
  work_days: number[] | null;
  work_hours_from: string | null;
  work_hours_to: string | null;
  cities: City[];
  contacts: Contact[];
  branches: Branch[];
  phones: Phone[];
  login: string | null;
  login_email: string | null;
  /**
   * Аккаунт владельца удалён: с этого момента идут 30 дней на возврат. Только
   * в админском ответе, как и `login`; кабинету приезжает `undefined`.
   */
  account_deleted_at?: string | null;
  /** Грейс истёк и аккаунт обезличен: вернуть его уже нельзя. */
  account_anonymized_at?: string | null;
  /**
   * Непрозрачный идентификатор компании в партнёрской ссылке. Приезжает только
   * в админском ответе; `null` — api-server старее миграции 156.
   */
  ref_token: string | null;
};

/**
 * Снимок формы, с которым сравнивается текущее состояние.
 *
 * Отдельный тип, а не сам `CompanyProfile`: сравнивать надо ровно те поля,
 * которые форма умеет менять, и приводить их к одному виду (время — «ЧЧ:ММ»,
 * пустая строка вместо null). Иначе `null` против `""` каждый раз читался бы
 * как несохранённое изменение.
 */
export type ProfileForm = {
  name: string;
  about: string;
  description: string;
  isPublished: boolean;
  orderEmailNotifications: boolean;
  isNationwide: boolean;
  workDays: number[];
  workFrom: string;
  workTo: string;
  cities: City[];
  contacts: Contact[];
  phones: PhoneRow[];
};

/**
 * Типы контактов, `contactTypeFor` и `validateContact` переехали в
 * `lib/contacts.ts`: тем же списком пользуется профиль специалиста, а вторая
 * копия правил проверки означала бы, что почта на одном экране правильная, а
 * на соседнем нет. Реэкспорт — чтобы импорты здешних файлов не менялись.
 */
export {
  CONTACT_TYPES,
  contactTypeFor,
  validateContact,
  type Contact,
  type ContactType,
} from "./contacts";

export const DAY_NAMES = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

/**
 * Чей профиль правим: свой (кабинет) или чужой по номеру (админка).
 *
 * `"me"`, а не id своей компании: кабинет её номера не знает и знать не
 * должен — карточку он получает по сессии, и поход за id встал бы перед
 * первым запросом экрана ради значения, которое сервер и так выведет из куки.
 */
export type CompanyScope = number | "me";

/** Базовый путь ручек компании: под ним живут logo, contacts, phones, branches. */
export function companyBase(scope: CompanyScope): string {
  return `/api/companies/${scope}`;
}

/**
 * Разбор ответа-ошибки переехал в `auth-client.ts`, к `extractError` и
 * `apiFetch`, про чей `null` он и знает: тем же разбором пользуется профиль
 * специалиста. Реэкспорт — чтобы импорты здешних файлов не менялись.
 */
export { errorFrom } from "./auth-client";

/** Адреса логотипа, загруженного в бакет, но ещё не поставленного компании. */
export type UploadedLogo = { logo_url: string; logo_thumbnail: string };

/**
 * Загрузить логотип сразу при выборе. Сервер кладёт файл в бакет и ничего не
 * пишет в карточку; ставит его `PUT .../logo` с этими адресами — по
 * «Сохранить» в профиле, по «Далее» в мастере.
 */
export async function uploadLogoFile(scope: CompanyScope, file: File): Promise<UploadedLogo> {
  const data = new FormData();
  data.append("file", file);
  const response = await apiFetch(`${companyBase(scope)}/logo/upload`, {
    method: "POST",
    formData: data,
  });
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Попробуйте ещё раз."));
  }
  return (await response.json()) as UploadedLogo;
}

/** Поставить компании заранее загруженный логотип. */
export async function attachLogo(scope: CompanyScope, logo: UploadedLogo): Promise<void> {
  const response = await apiFetch(`${companyBase(scope)}/logo`, { method: "PUT", body: logo });
  if (!response || !response.ok) {
    throw new Error(await errorFrom(response, "Не удалось сохранить логотип"));
  }
}

/**
 * Карточка компании для формы.
 *
 * У админа это `/{id}/admin`, а не `/{id}`: обычная ручка отдаёт публичный
 * вид карточки, без логина и токена партнёрской ссылки. Кабинету отдельная
 * ручка не нужна — `me` и так отвечает только про свою компанию.
 */
export async function loadCompanyProfile(
  scope: CompanyScope,
): Promise<CompanyProfile | null> {
  const response = await apiFetch(
    scope === "me" ? companyBase(scope) : `${companyBase(scope)}/admin`,
  );
  if (!response || !response.ok) return null;
  return (await response.json()) as CompanyProfile;
}

/**
 * Подсказки адреса и причина, по которой их нет.
 *
 * Пустой список на отказе был бы неправдой: «адрес не нашёлся» и «сервис
 * адресов не ответил» человек исправляет по-разному, а выглядело это одинаково
 * (NEC-287). Текст отказа приезжает из `detail` api-server.
 */
export async function suggestAddress(query: string): Promise<Suggested<AddressSuggestion>> {
  const response = await apiFetch("/api/address/suggest", {
    method: "POST",
    body: { q: query },
  });
  return readSuggested<AddressSuggestion>(response);
}

/** «ЧЧ:ММ» из «ЧЧ:ММ:СС», которое приезжает от api-server. */
export function trimTime(value: string | null): string {
  return value ? String(value).slice(0, 5) : "";
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function pluralPhones(count: number): string {
  const mod10 = count % 10;
  const mod100 = count % 100;
  if (mod10 === 1 && mod100 !== 11) return `${count} номер`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return `${count} номера`;
  return `${count} номеров`;
}

/** Согласование сказуемого с числом номеров: «удалится 1 номер», «удалятся 2». */
export function pluralPhonesVerb(count: number): string {
  return count % 10 === 1 && count % 100 !== 11 ? "удалится" : "удалятся";
}

export function branchLabel(branch: Branch): string {
  return branch.name?.trim() || branch.address || "Точка продаж";
}

/** Тип контакта по его сохранённому имени. Неизвестное имя — «Другое». */


const ALLOWED_IMAGE_MIME = ["image/jpeg", "image/png", "image/webp"];
const ALLOWED_IMAGE_EXT = /\.(jpe?g|png|webp)$/i;
const MAX_LOGO_BYTES = 2 * 1024 * 1024;

/** `null` — файл годится; строка — что показать человеку. */
export function validateLogo(file: File): string | null {
  if (!ALLOWED_IMAGE_MIME.includes(file.type) || !ALLOWED_IMAGE_EXT.test(file.name)) {
    return "Допустимые форматы: JPEG, PNG, WebP.";
  }
  if (file.size > MAX_LOGO_BYTES) return "Размер файла не должен превышать 2 МБ.";
  return null;
}

/** Сравнение форм: что именно считается несохранённым изменением. */
export function formsEqual(a: ProfileForm, b: ProfileForm): boolean {
  if (a.name.trim() !== b.name.trim()) return false;
  if (a.about.trim() !== b.about.trim()) return false;
  if (a.description.trim() !== b.description.trim()) return false;
  if (a.isPublished !== b.isPublished) return false;
  if (a.orderEmailNotifications !== b.orderEmailNotifications) return false;
  if (a.isNationwide !== b.isNationwide) return false;
  if (a.workFrom !== b.workFrom || a.workTo !== b.workTo) return false;

  const days = (form: ProfileForm) => [...form.workDays].sort((x, y) => x - y).join(",");
  if (days(a) !== days(b)) return false;

  const cityIds = (form: ProfileForm) =>
    form.cities.map((city) => city.id).sort((x, y) => x - y).join(",");
  if (cityIds(a) !== cityIds(b)) return false;

  const contacts = (form: ProfileForm) => JSON.stringify(collectContacts(form.contacts));
  if (contacts(a) !== contacts(b)) return false;

  const phones = (form: ProfileForm) => JSON.stringify(collectPhones(form.phones));
  if (phones(a) !== phones(b)) return false;

  return true;
}

/** Только заполненные контакты — пустые строки формы серверу не нужны. */
export function collectContacts(contacts: Contact[]): Contact[] {
  return contacts
    .map((contact) => ({ name: contact.name.trim(), value: contact.value.trim() }))
    .filter((contact) => contact.name && contact.value);
}

export function collectPhones(phones: PhoneRow[]): Phone[] {
  return phones
    .filter((phone) => phone.value.trim())
    .map((phone) => ({
      value: phone.value.trim(),
      name: phone.name?.trim() || null,
      branch_id: phone.branch_id ?? null,
      city_id: phone.city_id ?? null,
    }));
}

/** Снимок формы из ответа сервера. */
export function formFrom(company: CompanyProfile, uid: () => string): ProfileForm {
  return {
    name: company.name || "",
    about: company.about || "",
    description: company.description || "",
    isPublished: !!company.is_published,
    // `!== false`, а не `!!`: старый бэкенд без колонки (миграция 153 не
    // применена) обязан читаться как «включено», ровно как её DEFAULT.
    orderEmailNotifications: company.order_email_notifications !== false,
    isNationwide: !!company.is_nationwide,
    workDays: company.work_days ?? [],
    workFrom: trimTime(company.work_hours_from),
    workTo: trimTime(company.work_hours_to),
    cities: (company.cities ?? []).map((city) => ({ id: city.id, name: city.name })),
    contacts: (company.contacts ?? []).map((contact) => ({
      name: contact.name,
      value: contact.value,
    })),
    phones: (company.phones ?? []).map((phone) => ({
      uid: uid(),
      value: phone.value || "",
      name: phone.name || "",
      branch_id: phone.branch_id ?? null,
      city_id: phone.city_id ?? null,
    })),
  };
}

/**
 * Показать или скрыть профиль компании прямо со списка товаров. Тот же
 * `PATCH /companies/me`, что у формы профиля: сервер сам пересобирает документы
 * товаров, потому что их видимость зависит от публикации компании.
 */
export async function setCompanyPublished(published: boolean): Promise<void> {
  const response = await apiFetch(companyBase("me"), { method: "PATCH", body: { is_published: published } });
  if (!response || !response.ok) {
    throw new Error(
      await errorFrom(response, published ? "Не удалось опубликовать профиль" : "Не удалось скрыть профиль"),
    );
  }
}
