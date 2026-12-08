/**
 * Парсеры компаний — типы, справочник подписей и запросы админского раздела.
 *
 * **Модель одна: у компании есть список парсеров.** Официальный шаблон доступен
 * всем и в списке не лежит; выданный компании формат просто добавляется рядом и
 * приезжает пунктом в мастер импорта (`_company_importers_payload` склеивает
 * список именно так). Ни один выданный парсер не становится «главным» — выбор
 * формата делает человек при загрузке.
 *
 * В базе список собран из двух таблиц, и это наследство, а не смысл:
 *
 *  * `company_importer_access` (миграция 019) — собственно список. Many-to-many,
 *    сюда и пишутся все новые назначения;
 *  * `company_settings.custom_importer_slug` — одиночная колонка, оставшаяся от
 *    времени, когда парсер у компании мог быть только один. Читается она в
 *    одном месте: `resolve_importer_slug` берёт её, если импорт начали вообще
 *    без слага. Сегодня так приходит только чужой вызов API — мастер формат
 *    всегда передаёт, а у фида слаг записан в самом источнике.
 *
 * Поэтому назначение пишет в `access`, а `custom_importer_slug` только
 * показывается и снимается: заводить через интерфейс новые записи в колонке,
 * которая держит ровно одно значение и молча перетирает предыдущее, — способ
 * получить «назначил второй, пропал первый» без единого сообщения на экране.
 *
 * Названия компаний приезжают отдельным объектом `company`: их подставляет
 * api-server join'ом по `company_id`. Сам catalog-importer о `mydb` не знает —
 * у него свой пользователь БД.
 *
 * Клиентский модуль: `next/headers` сюда не импортируется.
 */

import { apiFetch } from "./auth-client";

/** Слаг стандартного парсера платформы. Совпадает с `DEFAULT_IMPORTER_SLUG`. */
export const DEFAULT_IMPORTER = "xlsx";

/** Парсер из реестра catalog-importer (`importers/registry.py`). */
export type ImporterInfo = {
  slug: string;
  /** Расширения, которые примет `parse_file`. */
  extensions: string[];
  /**
   * Из них те, что принимает ручная загрузка. Пустой список означает «этот
   * формат приезжает только ссылкой»: приёмка файлов держит свой короткий
   * список, и обещать в диалоге выбора `.yml` она не должна.
   */
  upload_extensions: string[];
  /** Стандартный парсер платформы: назначить его «своим» нельзя. */
  is_default: boolean;
};

/** Компания из `mydb`, подставленная api-server'ом по `company_id`. */
export type CompanyBrief = {
  id: number;
  name: string;
  logo: string | null;
  logo_thumbnail: string | null;
};

/**
 * Настройки импорта одной компании.
 *
 * `company: null` — компанию по этому id не нашли: её удалили, а запись в
 * `catalog_import` осталась (внешнего ключа на `mydb.companies` там нет).
 * Такую строку не прячем — она и есть повод убрать настройку.
 */
export type CompanyImporters = {
  company_id: number;
  custom_importer_slug: string | null;
  access_slugs: string[];
  company?: CompanyBrief | null;
};

export class ImporterRequestError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.status = status;
  }
}

function detailText(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const first = detail[0] as { msg?: unknown } | undefined;
    if (first && typeof first.msg === "string") return first.msg;
  }
  return "";
}

async function request<T>(path: string, init?: Parameters<typeof apiFetch>[1]): Promise<T> {
  const response = await apiFetch(path, init);
  if (!response) throw new ImporterRequestError("Не удалось связаться с сервером.");
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new ImporterRequestError(
      detailText(body?.detail) || "Не удалось выполнить запрос. Попробуйте ещё раз.",
      response.status,
    );
  }
  if (response.status === 204) return null as T;
  return (await response.json().catch(() => null)) as T;
}

/** Реестр парсеров — то, из чего выбирают при назначении. */
export async function fetchImporters(): Promise<ImporterInfo[]> {
  const data = await request<{ importers?: ImporterInfo[] }>("/api/import/importers");
  return Array.isArray(data?.importers) ? data.importers : [];
}

/** Компании, которым назначен хоть один непубличный парсер. */
export async function fetchCompaniesWithImporters(): Promise<CompanyImporters[]> {
  const data = await request<{ companies?: CompanyImporters[] }>(
    "/api/import/admin/importers/companies",
  );
  return Array.isArray(data?.companies) ? data.companies : [];
}

/** Список парсеров компании: всё, что ей выдано, без деления на «главный». */
export function companySlugs(row: CompanyImporters): string[] {
  const slugs = [...row.access_slugs];
  const custom = row.custom_importer_slug;
  if (custom && !slugs.includes(custom)) slugs.push(custom);
  return slugs.sort();
}

/** Выдать компании парсер. Пишем в список, а не в одиночную колонку. */
export async function assignImporter(companyId: number, slug: string): Promise<void> {
  await request(
    `/api/import/admin/companies/${companyId}/importers/${encodeURIComponent(slug)}/access`,
    { method: "PUT" },
  );
}

/**
 * Убрать парсер у компании.
 *
 * Два запроса, а не один, потому что слаг может лежать в обеих таблицах сразу:
 * миграция 019 скопировала старые `custom_importer_slug` в список, оригинал не
 * тронув. Убрать только из списка значило бы оставить формат работать
 * умолчанием в `resolve_importer_slug` — на экране пропал, в разборе остался.
 */
export async function removeImporter(
  row: CompanyImporters,
  slug: string,
): Promise<void> {
  if (row.access_slugs.includes(slug)) {
    await request(
      `/api/import/admin/companies/${row.company_id}/importers/${encodeURIComponent(slug)}/access`,
      { method: "DELETE" },
    );
  }
  if (row.custom_importer_slug === slug) {
    await request(`/api/import/admin/companies/${row.company_id}/custom-importer`, {
      method: "DELETE",
    });
  }
}

/**
 * Подпись парсера для экрана.
 *
 * Справочник неполный сознательно: слаг приезжает из реестра сервиса, и новый
 * парсер там появится раньше, чем строка здесь. Незнакомый слаг показывается
 * как есть — это честнее, чем «Неизвестный формат» вместо имени, которое
 * админ и так узнаёт по названию поставщика.
 */
const IMPORTER_NAMES: Record<string, string> = {
  apphome_commerceml: "AppHome CommerceML",
  legacy: "Старый шаблон платформы",
  lighttech: "Lighttech",
  mtmltd: "МТМ",
  tilda: "Tilda",
  xlsx: "Официальный шаблон",
  yml: "YML (Яндекс.Маркет)",
};

export function importerName(slug: string): string {
  return IMPORTER_NAMES[slug] ?? slug;
}

/** «.xlsx» → «XLSX»; несколько расширений — через запятую. */
export function formatExtensions(extensions: string[]): string {
  return extensions.map((ext) => ext.replace(/^\./, "").toUpperCase()).join(", ");
}

/**
 * Подпись компании в строке.
 *
 * Название из `mydb`, если приехало; иначе голый id. Придумывать название по
 * слагу парсера нельзя — «mtmltd» это формат выгрузки, а не имя компании, и
 * один парсер может быть выдан нескольким.
 */
export function companyLabel(row: CompanyImporters): string {
  return row.company?.name || `Компания #${row.company_id}`;
}
