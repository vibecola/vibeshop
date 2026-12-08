"use client";

import { useEffect, useState } from "react";

import { Icon } from "@/components/icons";
import { AndroidGlyph, AppleGlyph } from "@/components/site/StoreGlyphs";

type Platform = "ios" | "android";

/**
 * Переключатель «iPhone / Android» на странице скачивания.
 *
 * Платформа определяется на клиенте, а не на сервере по User-Agent: страница
 * статическая и раздаётся из кэша, поэтому серверное определение попало бы в
 * кэш вместе с ответом и показывало бы всем платформу первого посетителя.
 *
 * До определения открыта вкладка iOS — то же значение по умолчанию, что и в
 * шаблоне Jinja. Обе карточки в разметке есть всегда, поэтому обе ссылки видны
 * поисковику независимо от того, что покажется человеку.
 */
export function PlatformTabs() {
  const [platform, setPlatform] = useState<Platform>("ios");

  useEffect(() => {
    const ua = navigator.userAgent || "";
    const isIOS =
      /iPhone|iPad|iPod/.test(ua) ||
      // iPad с iPadOS 13+ представляется macOS — отличаем по тач-экрану.
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    if (isIOS) setPlatform("ios");
    else if (/Android/.test(ua)) setPlatform("android");
  }, []);

  return (
    <>
      <div className="mb-5 flex rounded-xl border border-neutral-border bg-neutral-border/40 p-1">
        <Tab
          active={platform === "ios"}
          onSelect={() => setPlatform("ios")}
          icon={<AppleGlyph className="h-[18px] w-[18px]" />}
          label="iPhone / iPad"
        />
        <Tab
          active={platform === "android"}
          onSelect={() => setPlatform("android")}
          icon={<AndroidGlyph className="h-[18px] w-[18px]" />}
          label="Android"
        />
      </div>

      <Panel hidden={platform !== "ios"}>
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-xl bg-neutral-text">
            <AppleGlyph className="h-5 w-5 text-white" />
          </div>
          <div>
            <div className="text-sm font-bold text-neutral-text">Для устройств Apple</div>
            <div className="text-xs text-neutral-text-secondary">iPhone и iPad · App Store</div>
          </div>
        </div>
        <p className="text-[13px] leading-relaxed text-neutral-text-secondary sm:text-sm">
          Приложение доступно в App Store. Нажмите кнопку ниже, чтобы перейти на страницу
          приложения и установить его.
        </p>
        <a
          href="/get/ios?utm_source=site&utm_medium=web&utm_campaign=app_install&utm_content=download_page"
          target="_blank"
          rel="noopener"
          className="flex h-[52px] w-full cursor-pointer items-center justify-center gap-2.5 rounded-xl bg-neutral-text px-5 text-[15px] font-bold leading-normal tracking-wide text-white no-underline shadow-lg transition-all duration-base hover:bg-black active:scale-[0.97] sm:h-14 sm:text-base"
        >
          <AppleGlyph className="h-6 w-6" />
          Открыть в App Store
        </a>
      </Panel>

      <Panel hidden={platform !== "android"}>
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 flex-shrink-0 items-center justify-center rounded-xl bg-[#3ddc84]/15">
            <AndroidGlyph className="h-6 w-6 text-[#3ddc84]" />
          </div>
          <div>
            <div className="text-sm font-bold text-neutral-text">Для устройств Android</div>
            <div className="text-xs text-neutral-text-secondary">
              Смартфоны и планшеты · Google Play
            </div>
          </div>
        </div>
        <p className="text-[13px] leading-relaxed text-neutral-text-secondary sm:text-sm">
          Приложение доступно в Google Play. Нажмите кнопку ниже, чтобы перейти на страницу
          приложения и установить его.
        </p>
        <a
          href="/get/android?utm_source=site&utm_medium=web&utm_campaign=app_install&utm_content=download_page"
          target="_blank"
          rel="noopener"
          className="flex h-[52px] w-full cursor-pointer items-center justify-center gap-2.5 rounded-xl bg-primary px-5 text-[15px] font-bold leading-normal tracking-wide text-white no-underline shadow-lg shadow-primary/25 transition-all duration-base hover:bg-primary-dark active:scale-[0.97] sm:h-14 sm:text-base"
        >
          <Icon name="download" className="text-[22px]" />
          Открыть в Google Play
        </a>
      </Panel>
    </>
  );
}

function Tab({
  active,
  onSelect,
  icon,
  label,
}: {
  active: boolean;
  onSelect: () => void;
  icon: React.ReactNode;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={active}
      className={`flex h-11 flex-1 items-center justify-center gap-2 rounded-lg text-sm font-bold transition-all duration-base ${
        active
          ? "bg-white text-primary shadow-[0_1px_3px_rgba(17,20,24,0.10)]"
          : "text-neutral-text-secondary"
      }`}
    >
      {icon}
      {label}
    </button>
  );
}

// hidden, а не условный рендер: обе карточки должны остаться в HTML, иначе
// ссылка на второй стор пропадает из страницы, которую читает краулер.
function Panel({ hidden, children }: { hidden: boolean; children: React.ReactNode }) {
  return (
    <div
      hidden={hidden}
      className="overflow-hidden rounded-xl border border-neutral-border bg-neutral-surface shadow-xl"
    >
      <div className="flex flex-col gap-4 px-5 py-5 sm:px-8 sm:py-6">{children}</div>
    </div>
  );
}
