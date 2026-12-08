import type { Metadata, Viewport } from "next";

import { CookieConsent } from "@/components/site/CookieConsent";
import { PublicRuntime } from "@/components/site/PublicRuntime";
import { PwaSplash } from "@/components/site/PwaSplash";
import { IOS_STARTUP_IMAGES } from "@/lib/pwa-startup";

import { FAVICON } from "@/lib/site-icons";

/**
 * Оболочка публичной половины сайта: главная, вход, легальные страницы.
 *
 * Группа маршрутов `(public)`, а не общий корневой layout: кабинет
 * (`/analytics`) публичной обвязки не хочет. Ему не нужны ни плашка cookie, ни
 * заставка PWA, ни api.js — у него свой серверный гейт и свои данные. Скобки в
 * имени каталога на адрес не влияют, поэтому `(public)/page.tsx` — это `/`.
 *
 * Всё, что было в `<head>` base.html, разложено здесь: мета — через metadata и
 * viewport, скрипты — в PublicRuntime.
 */

export const metadata: Metadata = {
  // Значок берётся из корневого layout, а не пишется строкой второй раз:
  // вложенный `icons` в Next не дополняет родительский, а ЗАМЕНЯЕТ его целиком,
  // поэтому публичной половине приходится перечислить и его тоже. Разъехаться
  // двум путям теперь негде.
  icons: {
    icon: FAVICON,
    apple: "/pwa/apple-touch-icon.png",
    other: IOS_STARTUP_IMAGES.map(({ image, media }) => ({
      rel: "apple-touch-startup-image",
      url: image.src,
      media,
    })),
  },
  manifest: "/manifest.webmanifest",
  appleWebApp: {
    capable: true,
    title: "Благоустрой",
    statusBarStyle: "black-translucent",
  },
  other: {
    "mobile-web-app-capable": "yes",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  // viewport-fit=cover — ради env(safe-area-inset-*) в заставке PWA и в
  // отступах установленного приложения. Без него на iPhone с вырезом контент
  // прижимается к безопасной зоне, а зелёный фон заставки до края не доходит.
  viewportFit: "cover",
  themeColor: "#1d7a4f",
};

export default function PublicLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <PublicRuntime />
      <PwaSplash />
      {children}
      <CookieConsent />
    </>
  );
}
