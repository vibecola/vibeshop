/**
 * Короткие ссылки-диплинки: /p/ (товары), /c/ (компании), /e/ (специалисты),
 * /i/ (идеи), /a/ (статьи), /v/ (видео), /s/ (услуги компаний).
 *
 * Порт services/frontend/routers/shortlinks.py.
 *
 * Основной сценарий — Universal Links (iOS) и App Links (Android): при клике по
 * такой ссылке ОС сама открывает приложение (см. static/apple-app-site-association
 * и static/assetlinks.json). Страницы здесь — веб-заглушка на случай, когда
 * приложение не установлено или ссылку открыли на десктопе: интерстишл с
 * предложением установить приложение вместо 404.
 *
 * Специалисты (эксперты и мастера) живут в одной коллекции, поэтому им хватает
 * одного префикса /e/.
 */
import type { Metadata } from "next";

import type { IconName } from "@/components/icons";
import { INTERNAL_API_BASE_URL, SITE_ORIGIN } from "@/lib/env";

export type EntityPrefix = "p" | "c" | "e" | "i" | "a" | "v" | "s";

export const ENTITY_META: Record<
  EntityPrefix,
  { title: string; icon: IconName; description: string }
> = {
  p: {
    title: "Товар — в приложении «Благоустрой»",
    icon: "inventory_2",
    description: "Цена, фото и условия заказа в приложении «Благоустрой».",
  },
  c: {
    title: "Компания — в приложении «Благоустрой»",
    icon: "storefront",
    description: "Каталог и контакты компании в приложении «Благоустрой».",
  },
  e: {
    title: "Специалист — в приложении «Благоустрой»",
    icon: "architecture",
    description:
      "Портфолио, специализация и отзывы в приложении «Благоустрой».",
  },
  i: {
    title: "Идея — в приложении «Благоустрой»",
    icon: "lightbulb",
    description: "Готовый интерьер и товары к нему в приложении «Благоустрой».",
  },
  a: {
    title: "Статья — в приложении «Благоустрой»",
    icon: "article",
    description: "Статья о ремонте и обустройстве в приложении «Благоустрой».",
  },
  v: {
    title: "Видео — в приложении «Благоустрой»",
    icon: "play_circle",
    description:
      "Видео о ремонте, отделке и обустройстве в приложении «Благоустрой».",
  },
  s: {
    title: "Услуга — в приложении «Благоустрой»",
    icon: "handyman",
    description: "Цена, сроки и что входит в услугу — в приложении «Благоустрой».",
  },
};

const FETCH_TIMEOUT_MS = 3000;
const MAX_BODY_BYTES = 2_000_000;

/**
 * OG-карточка интерстишла.
 *
 * У компаний и специалистов есть публичные детальные ручки, поэтому в превью
 * уходят настоящие название и фото; у остальных префиксов данных нет, и
 * карточка родовая — иконка приложения плюс строка о том, что за ссылкой лежит.
 *
 * noindex здесь не мешает превью: мессенджеры и соцсети читают og:*-теги и на
 * robots не смотрят. А индексировать заглушку «откройте в приложении» незачем —
 * содержимого на ней нет.
 */
export function interstitialMetadata(
  prefix: EntityPrefix,
  code: string,
  override?: { title?: string | null; description?: string | null; image?: string | null },
): Metadata {
  const meta = ENTITY_META[prefix];
  const title = override?.title || meta.title;
  const description = override?.description || meta.description;
  const url = canonicalFor(prefix, code);
  const image = override?.image || fallbackPreviewImage();

  return {
    title,
    description,
    robots: { index: false, follow: false },
    alternates: { canonical: url },
    openGraph: {
      type: "website",
      siteName: "Благоустрой",
      locale: "ru_RU",
      title,
      description,
      url,
      images: [{ url: image, alt: title }],
    },
  };
}

/** Родовая картинка превью, когда у сущности своей нет. */
export function fallbackPreviewImage(): string {
  return `${SITE_ORIGIN}/pwa/apple-touch-icon.png`;
}

export function canonicalFor(prefix: EntityPrefix, code: string): string {
  return `${SITE_ORIGIN}/${prefix}/${encodeURIComponent(code)}`;
}

type Json = Record<string, unknown>;

/**
 * Публичная карточка сущности по share-коду — для OG-тегов.
 *
 * Ходим по внутреннему адресу api-server, а не через nginx: сервер-сервер, TLS
 * не нужен, лишний хоп тоже. Ограничение на размер тела не формальность —
 * ответ сюда попадает из внешнего сервиса, и читать его целиком без предела
 * значит отдать память под чужой контроль.
 */
async function fetchJson(path: string): Promise<Json> {
  const res = await fetch(`${INTERNAL_API_BASE_URL}${path}`, {
    headers: {
      Accept: "application/json",
      "User-Agent": "BuildShop-Share-Preview/1.0",
    },
    signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
    cache: "no-store",
  });
  if (!res.ok) {
    const error = new Error(`HTTP ${res.status}`) as Error & { status: number };
    error.status = res.status;
    throw error;
  }
  const text = await res.text();
  if (text.length > MAX_BODY_BYTES) throw new Error("Response is too large");
  const data = JSON.parse(text) as unknown;
  if (!data || typeof data !== "object" || Array.isArray(data)) {
    throw new Error("Response must be an object");
  }
  return data as Json;
}

/**
 * Вернуть карточку или null, если её нет, она скрыта или API недоступен.
 *
 * Скрытые карточки (`is_published`/`is_active` = false) в превью не попадают:
 * ссылкой на снятого с публикации специалиста могли поделиться раньше, и
 * разворачивать его имя и фото в чужом чате мы не должны.
 */
export async function loadPublicEntity(
  path: string,
  code: string,
): Promise<Json | null> {
  let data: Json;
  try {
    data = await fetchJson(`/api/${path}/${encodeURIComponent(code)}`);
  } catch {
    return null;
  }
  if (data.is_published === false || data.is_active === false) return null;
  return data;
}

export type ArticleLoad =
  | { state: "found"; article: Json }
  | { state: "missing" }
  | { state: "unavailable" };

/**
 * Статья для /a/: у неё, в отличие от прочих префиксов, три исхода, а не два.
 *
 * 404 от API — статьи нет, и страница обязана ответить тем же 404. Любая другая
 * неудача (таймаут, 5xx) — это «мы не знаем», и отдавать на неё 404 нельзя:
 * краулер, поймавший нас в такую минуту, выкинет живой адрес из индекса.
 */
export async function loadArticle(code: string): Promise<ArticleLoad> {
  try {
    return { state: "found", article: await fetchJson(`/api/articles/${encodeURIComponent(code)}`) };
  } catch (error) {
    if ((error as { status?: number }).status === 404) return { state: "missing" };
    return { state: "unavailable" };
  }
}

/**
 * «1 495 ₽» или «1 495 ₽/м²». Копейки скрываем, если они нулевые.
 *
 * Число доезжает из API то числом, то строкой — зависит от кодировщика,
 * поэтому разбираем оба варианта и на мусоре молча сдаёмся.
 */
export function formatPrice(value: unknown, unit?: unknown): string | null {
  if (value === null || value === undefined) return null;
  const amount = Number(value);
  if (!Number.isFinite(amount)) return null;

  // Разряды разделяем сами, а не через toLocaleString("ru-RU"): образ
  // собирается на node:alpine, и Node там встречается с урезанной ICU, где
  // русской локали просто нет — цена молча станет «4,209 ₽». Разделитель
  // неразрывный (U+00A0), как в питоновской версии: с обычным пробелом цена
  // рвётся переносом строки посередине числа.
  const negative = amount < 0;
  const abs = Math.abs(amount);
  const whole = Math.trunc(abs);
  const grouped = String(whole).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  const fraction = Number.isInteger(abs)
    ? ""
    : "," + (abs - whole).toFixed(2).slice(2);
  const body = `${negative ? "-" : ""}${grouped}${fraction}`;

  const price = `${body} ₽`;
  return typeof unit === "string" && unit && unit !== "шт"
    ? `${price}/${unit}`
    : price;
}

/** Обрезать описание до длины, которую мессенджеры реально показывают. */
export function clamp(text: unknown, limit = 200): string | null {
  if (typeof text !== "string" || !text) return null;
  const normalized = text.split(/\s+/).filter(Boolean).join(" ");
  if (!normalized) return null;
  if (normalized.length <= limit) return normalized;
  return normalized.slice(0, limit - 1).replace(/[ ,.;:]+$/, "") + "…";
}

/** Относительный путь из API превращаем в абсолютный: OG-теги иначе не работают. */
export function absolutePublicUrl(value: unknown): string | null {
  if (typeof value !== "string" || !value) return null;
  if (value.startsWith("http://") || value.startsWith("https://")) return value;
  return `${SITE_ORIGIN}/${value.replace(/^\/+/, "")}`;
}

/** Первое изображение товара — то же, что стоит первым в его карточке. */
export function firstProductImage(product: Json): string | null {
  const images = Array.isArray(product.images) ? [...(product.images as Json[])] : [];
  images.sort(
    (a, b) => Number(a?.sort_order ?? 0) - Number(b?.sort_order ?? 0),
  );
  for (const image of images) {
    const url = image?.image_url ?? image?.thumbnail_url;
    if (typeof url === "string" && url) return url;
  }
  return null;
}
