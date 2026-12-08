import { headers } from "next/headers";

import { Icon } from "@/components/icons";
import { assetQuery } from "@/lib/env";
import { platformFrom, StoreButton } from "./StoreButton";

/**
 * Статья по короткой ссылке `/a/` снята с публикации или её никогда не было.
 * Отдаётся с кодом 404 (`notFound()` из `app/a/[code]/page.tsx`).
 *
 * Найденная статья этого экрана не видит: `/a/` уводит её на собственную
 * страницу `/articles/{слова}-{id}`. Раньше здесь же жил экран-превью с обложкой
 * и кнопкой магазина, но текст статьи теперь есть на сайте целиком, и превью
 * стало лишним шагом перед ним.
 */
export async function ArticleMissing() {
  const platform = platformFrom((await headers()).get("user-agent") ?? "");

  return (
    <main className="relative flex min-h-dvh w-full items-center justify-center overflow-hidden px-4 py-8 sm:px-6">
      <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden="true">
        <div
          className="absolute rounded-full bg-primary/10 blur-3xl"
          style={{ left: "-6rem", top: "-6rem", width: "20rem", height: "20rem" }}
        />
        <div
          className="absolute rounded-full bg-primary/10 blur-3xl"
          style={{ right: "-6rem", bottom: "-7rem", width: "24rem", height: "24rem" }}
        />
      </div>

      <div className="relative z-10 w-full max-w-xl">
        <a
          href="/"
          className="mb-5 flex items-center justify-center gap-2.5 text-neutral-text no-underline"
          aria-label="Благоустрой — на главную"
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={`/static/logo.png${assetQuery()}`}
            alt=""
            className="h-11 w-11 object-contain"
          />
          <span className="text-xl font-black tracking-tight">Благоустрой</span>
        </a>

        <div className="overflow-hidden rounded-2xl border border-neutral-border bg-neutral-surface shadow-xl">
          <div className="flex flex-col items-center px-5 py-10 text-center sm:px-8">
            <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-primary/10">
              <Icon name="article" className="text-3xl text-primary" />
            </div>
            <h1 className="mt-5 text-2xl font-black text-neutral-text">Статья не найдена</h1>
            <p className="mt-2 text-sm leading-relaxed text-neutral-text-secondary">
              Возможно, её сняли с публикации. Другие статьи есть в приложении.
            </p>
            <div className="mt-6">
              <StoreButton platform={platform} medium="article_share" />
            </div>
            <p className="mt-3 text-center text-[11px] leading-relaxed text-neutral-text-secondary">
              Бесплатно для iOS и Android
            </p>
          </div>
        </div>
      </div>
    </main>
  );
}
