import { headers } from "next/headers";

import { Icon } from "@/components/icons";
import { ENTITY_META, type EntityPrefix } from "@/lib/shortlinks";
import { AppLinkLogo, platformFrom, StoreButton } from "./StoreButton";

/**
 * Интерстишл короткой ссылки — порт templates/applink.html.
 *
 * Видимая страница всегда одна и та же: предложение открыть ссылку в
 * приложении. Различается только OG-карточка, и её собирает страница-роут через
 * `generateMetadata` — сюда данные сущности не приходят вовсе.
 *
 * noindex ставит каждая страница-роут в своих метаданных (на FastAPI это делал
 * base.html для всех сразу). На превью в мессенджерах это не влияет: они читают
 * og:*-теги и на robots не смотрят.
 */
export async function AppLinkInterstitial({ prefix }: { prefix: EntityPrefix }) {
  const meta = ENTITY_META[prefix];
  const platform = platformFrom((await headers()).get("user-agent") ?? "");

  return (
    <div className="relative flex min-h-dvh w-full flex-col justify-center items-center overflow-hidden">
      <div className="absolute inset-0 z-0 pointer-events-none overflow-hidden">
        <div className="absolute -top-[20%] -left-[10%] w-[70%] h-[70%] rounded-full bg-gradient-to-br from-primary/15 to-transparent blur-3xl opacity-30" />
        <div className="absolute top-[40%] -right-[10%] w-[60%] h-[60%] rounded-full bg-gradient-to-tl from-primary/8 to-transparent blur-3xl opacity-30" />
        <div
          className="absolute inset-0 opacity-0 sm:opacity-[0.03]"
          style={{
            backgroundImage: "radial-gradient(#137fec 1px, transparent 1px)",
            backgroundSize: "32px 32px",
          }}
        />
      </div>

      <div className="flex w-full max-w-md flex-col z-10 px-5 sm:px-4 py-8">
        <AppLinkLogo />

        <div className="bg-neutral-surface shadow-xl rounded-2xl border border-neutral-border overflow-hidden">
          <div className="px-5 py-6 sm:px-8 sm:py-8 flex flex-col items-center text-center gap-4">
            <div className="w-16 h-16 rounded-2xl bg-primary/10 flex items-center justify-center">
              <Icon name={meta.icon} className="text-[32px] text-primary" />
            </div>

            <div>
              <h1 className="text-neutral-text text-xl sm:text-2xl font-black leading-tight tracking-[-0.02em] mb-2">
                {meta.title}
              </h1>
              <p className="text-[13px] sm:text-sm text-neutral-text-secondary leading-relaxed">
                Откройте эту ссылку в приложении «Благоустрой». Если приложение
                установлено — оно откроется автоматически. Если нет — установите
                его ниже.
              </p>
            </div>

            <StoreButton platform={platform} medium="applink" />
          </div>
        </div>
      </div>
    </div>
  );
}
