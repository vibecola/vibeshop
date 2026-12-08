import type { MetadataRoute } from "next";

import { SITE_ORIGIN } from "@/lib/env";

export const dynamic = "force-static";

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "Благоустрой",
    short_name: "Благоустрой",
    description: "Сервис благоустройства и товаров для дома",
    // Отдельный прекешированный документ запуска рисует заставку до первого
    // сетевого ответа. Корневой документ для этого не подходит: iOS может
    // восстановить навигацию, пока origin висит в сетевом таймауте.
    start_url: "/pwa/start.html",
    scope: "/",
    display: "standalone",
    orientation: "portrait-primary",
    lang: "ru",
    background_color: "#2f7d32",
    theme_color: "#2f7d32",
    // Манифест называет «связанным приложением» сам себя: только так
    // `navigator.getInstalledRelatedApps()` во вкладке ответит, что кабинет на
    // этом телефоне уже стоит. Без этого установленному показывали «как
    // установить»: окна установки браузер ему уже не даёт, и отличить его от
    // браузера, который ставить не умеет, было нечем. Адрес обязан быть
    // абсолютным. `prefer_related_applications` здесь нет и быть не должно: он
    // отключает установку самого сайта.
    related_applications: [{ platform: "webapp", url: `${SITE_ORIGIN}/manifest.webmanifest` }],
    icons: [
      { src: "/pwa/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/pwa/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      { src: "/pwa/icons/icon-maskable-192.png", sizes: "192x192", type: "image/png", purpose: "maskable" },
      { src: "/pwa/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
