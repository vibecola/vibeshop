import type { Metadata } from "next";

import { assetQuery } from "./env";

/**
 * Мета публичной страницы: canonical, Open Graph, разрешение на индексацию.
 *
 * Абсолютные адреса здесь не пишутся: `metadataBase` в корневом layout берёт
 * их из SITE_ORIGIN, и относительный путь разворачивается сам. Захардкоженный
 * https://erablaga.ru (как в шаблонах Jinja) в дев-контуре уводил бы canonical
 * и og:url на прод, то есть на чужую страницу.
 *
 * `index: true` проставляется явно, хотя это и поведение по умолчанию: у сайта
 * умолчание обратное — `src/proxy.ts` вешает `X-Robots-Tag: noindex` на
 * всё, чего нет в `public-pages.ts`. Пусть страница, которую пускают в индекс,
 * говорит об этом сама, а не молчанием.
 */
export const OG_BANNER = {
  // Баннер строго 1200×630 — этого соотношения ждёт summary_large_image.
  // Собран из services/frontend/static/img/og-banner-source.html.
  url: `/static/img/og-banner.png${assetQuery()}`,
  type: "image/png",
  width: 1200,
  height: 630,
} as const;

export function publicMetadata(options: {
  path: string;
  title: string;
  description: string;
  ogTitle?: string;
  ogDescription?: string;
  /** Картинка карточки. `null` — как в шаблоне /download: там её нет. */
  image?: { url: string; type: string; width: number; height: number; alt?: string } | null;
  /**
   * Open Graph целиком. `false` — как у /privacy и /terms: карточка юридического
   * документа в мессенджере не нужна никому, и в шаблонах её не было.
   */
  og?: boolean;
}): Metadata {
  const {
    path,
    title,
    description,
    ogTitle,
    ogDescription,
    image = OG_BANNER,
    og = true,
  } = options;
  const base: Metadata = {
    // absolute, а не строка: в корневом layout у title стоит шаблон
    // «%s — Благоустрой», а заголовки страниц перенесены из шаблонов Jinja
    // вместе с этим хвостом. Без absolute получилось бы «… — Благоустрой —
    // Благоустрой», и это уехало бы прямо в выдачу.
    title: { absolute: title },
    description,
    alternates: { canonical: path },
    robots: { index: true, follow: true },
  };
  if (!og) return base;
  return {
    ...base,
    openGraph: {
      type: "website",
      siteName: "Благоустрой",
      locale: "ru_RU",
      title: ogTitle ?? title,
      description: ogDescription ?? description,
      url: path,
      ...(image ? { images: [image] } : {}),
    },
    ...(image ? { twitter: { card: "summary_large_image" } } : {}),
  };
}
