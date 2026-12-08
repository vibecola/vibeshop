import type { Metadata } from "next";

import { JsonLd } from "@/components/JsonLd";
import { assetQuery } from "@/lib/env";
import { breadcrumbs } from "@/lib/schema";
import { publicMetadata } from "@/lib/seo";

import { PlatformTabs } from "./PlatformTabs";

export const metadata: Metadata = {
  ...publicMetadata({
    path: "/download",
    title: "Скачать приложение «Благоустрой» для iOS и Android",
    description:
      "Скачайте бесплатное приложение «Благоустрой» для iPhone и Android: каталог товаров для ремонта, ИИ-дизайн интерьера, мастера и дизайнеры с портфолио.",
    ogTitle: "Скачать приложение «Благоустрой»",
    ogDescription:
      "Версии для iOS и Android. Каталог товаров, ИИ-дизайн интерьера, портфолио мастеров и дизайнеров.",
    // Карточки с картинкой у страницы не было и в шаблоне.
    image: null,
  }),
  robots: {
    index: true,
    follow: true,
    "max-image-preview": "large",
    "max-snippet": -1,
  },
};

export default function DownloadPage() {
  const v = assetQuery();
  return (
    <div className="relative flex min-h-dvh w-full flex-col items-center justify-center overflow-hidden">
      {/* Хлебные крошки: своя рич-сниппет-фича в выдаче. На главной такого блока
          нет и быть не должно — она сама корень. */}
      <JsonLd data={breadcrumbs([["Скачать приложение", "/download"]])} />

      {/* Декоративный фон */}
      <div className="pointer-events-none absolute inset-0 z-0 overflow-hidden">
        <div className="absolute -top-[20%] -left-[10%] h-[70%] w-[70%] rounded-full bg-gradient-to-br from-primary/15 to-transparent opacity-30 blur-3xl" />
        <div className="absolute top-[40%] -right-[10%] h-[60%] w-[60%] rounded-full bg-gradient-to-tl from-primary/8 to-transparent opacity-30 blur-3xl" />
        <div
          className="absolute inset-0 opacity-0 sm:opacity-[0.03]"
          style={{
            backgroundImage: "radial-gradient(#137fec 1px, transparent 1px)",
            backgroundSize: "32px 32px",
          }}
        />
      </div>

      <div className="z-10 flex w-full max-w-md flex-col px-5 py-8 sm:px-4">
        <div className="mb-6 flex justify-center sm:mb-8">
          <div className="flex items-center gap-2.5 sm:gap-3">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={`/static/logo.png${v}`}
              alt="Благоустрой"
              className="h-10 w-10 object-contain drop-shadow-lg sm:h-14 sm:w-14"
            />
            <div className="flex flex-col">
              <span className="text-xl font-black tracking-tight text-neutral-text sm:text-2xl">
                Благоустрой
              </span>
              <span className="text-[10px] font-semibold tracking-wide text-neutral-text-secondary uppercase sm:text-xs">
                дизайн &amp; ремонт
              </span>
            </div>
          </div>
        </div>

        <div className="mb-5 text-center sm:mb-6">
          <h1 className="text-2xl leading-tight font-black tracking-[-0.02em] text-neutral-text sm:text-3xl">
            Скачать приложение
          </h1>
        </div>

        <PlatformTabs />
      </div>
    </div>
  );
}
