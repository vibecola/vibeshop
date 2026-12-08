import { toLatin } from "./translit";

/**
 * Адреса публичных страниц: `/articles/kak-vybrat-divan-42`,
 * `/catalog/divan-milano-seryy-18342`.
 *
 * Страницу находят по числу в конце, а слова перед ним нужны людям и выдаче.
 * Отсюда три следствия, и все три решены здесь, а не на страницах:
 *
 * - **переименование ничего не ломает.** Старый адрес по-прежнему несёт тот же
 *   id, страница находит запись и отвечает 308 на новый адрес. Хранить историю
 *   старых адресов незачем. Для товара это главное: название переписывает
 *   каждый импорт фида;
 * - **одинаковые названия не спорят.** Сотне товаров «Плитка керамическая
 *   60x60» номер различит адреса сам, суффиксы `-2`, `-3` не нужны;
 * - **слова не обязаны совпадать с сервером.** api-server транслитерирует
 *   по-своему (`app/utils/slug.py`), но публичный адрес строит только этот
 *   сервис, и id всё равно главный: разойдись написание, человек получит
 *   переадресацию, а не 404.
 *
 * Слова обрезаются по границе слова. Название в сорок слов дало бы адрес на всю
 * строку выдачи, а поисковик показывает начало.
 *
 * Модуль один на все разделы: второй набор правил для адреса товара разошёлся
 * бы с адресом статьи в первой же мелочи вроде длины.
 */

const SLUG_MAX = 60;

/** Самый большой id, который принимает api-server (int4). */
const ID_MAX = 2_147_483_647;

export function slugWords(title: string): string {
  const words = toLatin(title).split(/[^a-z0-9]+/).filter(Boolean);
  let slug = "";
  for (const word of words) {
    const next = slug ? `${slug}-${word}` : word;
    if (next.length > SLUG_MAX) break;
    slug = next;
  }
  // Первое слово длиннее предела: лучше обрезанное слово, чем адрес из одного
  // номера.
  return slug || (words[0] ?? "").slice(0, SLUG_MAX);
}

function publicPath(
  section: "articles" | "catalog" | "catalog/kategoriya",
  id: number | string,
  title: string,
): string {
  const slug = slugWords(title);
  return `/${section}/${slug ? `${slug}-` : ""}${id}`;
}

export function articlePath(id: number | string, title: string): string {
  return publicPath("articles", id, title);
}

export function productPath(id: number | string, name: string): string {
  return publicPath("catalog", id, name);
}

/**
 * Категория: `/catalog/kategoriya/inzhenernaya-doska-452`.
 *
 * Лежит под `/catalog/`, а не рядом: так её открывает тот же префикс
 * `PUBLIC_PREFIXES`, что и товары, и путь читается как часть каталога. С
 * товаром адрес не спорит: у товара один сегмент после `/catalog/`, у
 * категории два, а голый `/catalog/kategoriya` остаётся 404 товарной страницы.
 */
export function categoryPath(id: number | string, name: string): string {
  return publicPath("catalog/kategoriya", id, name);
}

/**
 * Номер записи из последнего сегмента адреса, или `null`.
 *
 * Слова перед номером не проверяются вовсе: кириллица из адреса, скопированного
 * из мессенджера, или обрезанный хвост должны привести к странице
 * переадресацией, а не к 404. Принимается и голое число: так ведут ссылки,
 * собранные по одному номеру.
 */
export function idFromSegment(segment: string): number | null {
  const match = /^(?:[^/]*-)?([0-9]{1,10})$/.exec(segment);
  if (!match) return null;
  const id = Number(match[1]);
  return id > 0 && id <= ID_MAX ? id : null;
}

/**
 * Путь короткой ссылки из `share_url` api-server: `/a/{код}`, `/p/{код}`.
 *
 * Сервер собирает адрес с продовым доменом, и в деве абсолютная ссылка увела бы
 * на прод. Путь одинаков везде.
 */
export function shortLinkPath(shareUrl: unknown, prefix: "a" | "p"): string | null {
  if (typeof shareUrl !== "string") return null;
  try {
    const path = new URL(shareUrl).pathname;
    return new RegExp(`^/${prefix}/[A-Za-z0-9]+$`).test(path) ? path : null;
  } catch {
    return null;
  }
}
