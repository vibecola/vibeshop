import type { Metadata } from "next";
import { cache } from "react";

import { INTERNAL_API_BASE_URL, SITE_ORIGIN } from "./env";

/**
 * Диплинк-интерстишлы — порт routers/shortlinks.py.
 *
 * Основной сценарий этих адресов не веб: по ним работают Universal Links (iOS)
 * и App Links (Android), и ОС открывает приложение, не спрашивая сайт. Страница
 * нужна для двух случаев — приложение не установлено, и ссылку развернул
 * мессенджер ради превью. Поэтому видимая разметка у всех префиксов одна, а
 * различается только OG-карточка.
 *
 * Данные для карточки берутся у api-server по внутреннему адресу — тому же, по
 * которому ходит `apiGetAuthed`, но без куки: карточки публичные, и подставлять
 * сюда чью-то сессию нечего.
 */

export type EntityPrefix = "p" | "c" | "e" | "i" | "v" | "a";

type EntityMeta = { title: string; icon: string; description: string };

export const ENTITY_META: Record<EntityPrefix, EntityMeta> = {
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
    description: "Портфолио, специализация и отзывы в приложении «Благоустрой».",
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
    description: "Видео о ремонте, отделке и обустройстве в приложении «Благоустрой».",
  },
};

/** Картинка, когда своей у сущности нет. Абсолютная: OG относительных не знает. */
export function fallbackPreviewImage(): string {
  return `${SITE_ORIGIN}/pwa/apple-touch-icon.png`;
}

export type PublicEntity = Record<string, unknown>;

/**
 * Публичная карточка сущности по share-коду.
 *
 * `null` — нет, скрыта или api-server не ответил. Различать эти случаи здесь
 * незачем: во всех трёх показывается родовая карточка, и других вариантов нет.
 *
 * Снятые с публикации не разворачиваются намеренно: ссылкой на специалиста
 * могли поделиться, пока он был виден, и разворачивать его имя и фото в чужом
 * чате после снятия мы не должны.
 *
 * `cache` из React обязателен: за карточкой ходят дважды — из
 * `generateMetadata` ради OG-тегов и из самой страницы, — и без дедупликации
 * каждый разворот ссылки в мессенджере стоил бы api-server двух запросов.
 */
export const loadPublicEntity = cache(async function loadPublicEntity(
  path: string,
  ref: string,
): Promise<PublicEntity | null> {
  const data = await fetchJson(`/api/${path}/${encodeURIComponent(ref)}`);
  if (!data) return null;
  if (data.is_published === false || data.is_active === false) return null;
  return data;
});

/**
 * GET к api-server без куки, с таймаутом.
 *
 * Три секунды — столько же, сколько стояло в shortlinks.py. Больше нельзя:
 * страницу ждёт краулер мессенджера, у которого свой лимит, и превью он
 * попросту не покажет, а не покажет позже.
 */
export async function fetchJson(path: string): Promise<PublicEntity | null> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  try {
    const res = await fetch(`${INTERNAL_API_BASE_URL}${path}`, {
      headers: { Accept: "application/json", "User-Agent": "BuildShop-Share-Preview/1.0" },
      signal: controller.signal,
      cache: "no-store",
    });
    if (!res.ok) return null;
    const data: unknown = await res.json();
    if (!data || typeof data !== "object" || Array.isArray(data)) return null;
    return data as PublicEntity;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * «1 495 ₽» или «1 495 ₽/м²». Копейки скрываем, если они нулевые.
 *
 * Сумма доезжает из api то числом, то строкой — зависит от кодировщика, поэтому
 * разбираем оба варианта и на мусоре молча сдаёмся.
 */
export function formatPrice(value: unknown, unit?: unknown): string | null {
  if (value === null || value === undefined) return null;
  const amount = typeof value === "number" ? value : Number(String(value));
  if (!Number.isFinite(amount)) return null;

  const body =
    Number.isInteger(amount)
      ? new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 }).format(amount)
      : new Intl.NumberFormat("ru-RU", {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        }).format(amount);

  const price = `${body} ₽`;
  // Единицу «шт» не подписываем: «1 495 ₽/шт» читается как ошибка вёрстки.
  return typeof unit === "string" && unit && unit !== "шт" ? `${price}/${unit}` : price;
}

/** Обрезать описание до длины, которую мессенджеры реально показывают. */
export function clamp(text: unknown, limit = 200): string | null {
  if (typeof text !== "string" || !text.trim()) return null;
  const normalized = text.split(/\s+/).filter(Boolean).join(" ");
  if (normalized.length <= limit) return normalized;
  return `${normalized.slice(0, limit - 1).replace(/[\s,.;:]+$/, "")}…`;
}

/** Относительный путь из api-server развернуть в абсолютный адрес сайта. */
export function absoluteUrl(value: unknown): string | null {
  if (typeof value !== "string" || !value) return null;
  if (value.startsWith("http://") || value.startsWith("https://")) return value;
  return `${SITE_ORIGIN}/${value.replace(/^\/+/, "")}`;
}

/**
 * Мета интерстишла.
 *
 * `noindex` — как и раньше: страница живёт ради перехода в приложение, а превью
 * мессенджеров строится по og:*-тегам и на robots не смотрит. Индексировать же
 * её нельзя — в выдаче она конкурировала бы с настоящей карточкой в приложении
 * и вела бы в тупик.
 */
export function applinkMetadata(options: {
  path: string;
  ogTitle: string;
  description: string;
  image?: string | null;
  type?: "website" | "article";
  twitter?: boolean;
  title?: string;
}): Metadata {
  const { path, ogTitle, description, image, type = "website", twitter = false } = options;
  const url = `${SITE_ORIGIN}${path}`;
  const preview = image || fallbackPreviewImage();

  return {
    title: { absolute: `${options.title ?? ogTitle} — Благоустрой` },
    description,
    alternates: { canonical: url },
    robots: { index: false, follow: false },
    openGraph: {
      type,
      siteName: "Благоустрой",
      locale: "ru_RU",
      title: ogTitle,
      description,
      url,
      images: [{ url: preview, alt: ogTitle }],
    },
    ...(twitter
      ? {
          twitter: {
            card: "summary_large_image",
            title: ogTitle,
            description,
            images: [preview],
          },
        }
      : {}),
  };
}
