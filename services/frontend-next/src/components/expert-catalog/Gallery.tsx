"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { usePhone } from "@/components/cabinet/usePhone";
import { Icon } from "@/components/icons";
import type { CatalogPhoto } from "@/lib/expert-catalog";

/**
 * Фотографии товара.
 *
 * Оригинал листал их двумя круглыми стрелками поверх снимка и менял `src` у
 * одного `<img>` с паузой в 120 мс на затухание. На телефоне это неверно
 * дважды: стрелки занимают снимок собой, а листают фотографии пальцем. Здесь
 * снимки лежат лентой с прилипанием (`snap`), и листает их родная прокрутка —
 * то есть 1:1 с пальцем, с инерцией и с возможностью передумать на полпути.
 * Своей физики для этого писать не нужно, а написанная была бы хуже родной.
 *
 * **Положение хранит сама лента, а не состояние компонента.** Номер снимка
 * считается из `scrollLeft`, стрелки и превью не «переключают снимок», а
 * прокручивают ленту к нему. Второе число рядом с прокруткой разошлось бы с
 * ней на первом же жесте, прерванном посередине.
 *
 * **Превью и стрелки — только на широком экране**, и это `usePhone`, а не
 * `md:hidden`. Пальцу они не нужны: он уже листает саму ленту, а ряд превью
 * под снимком на телефоне занимает высоту ради второго способа сделать то же
 * самое. Счётчик в углу остаётся везде — он отвечает на «сколько их всего»,
 * а не листает.
 */
export function Gallery({ photos, alt }: { photos: CatalogPhoto[]; alt: string }) {
  const phone = usePhone();
  const trackRef = useRef<HTMLDivElement>(null);
  const [index, setIndex] = useState(0);

  const sync = useCallback(() => {
    const track = trackRef.current;
    if (!track || track.clientWidth === 0) return;
    setIndex(Math.round(track.scrollLeft / track.clientWidth));
  }, []);

  useEffect(() => {
    const track = trackRef.current;
    if (!track) return;
    let frame = 0;
    const onScroll = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        sync();
      });
    };
    track.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      track.removeEventListener("scroll", onScroll);
      if (frame) cancelAnimationFrame(frame);
    };
  }, [sync]);

  const goTo = useCallback((next: number) => {
    const track = trackRef.current;
    if (!track) return;
    const target = Math.max(0, Math.min(next, track.children.length - 1));
    track.scrollTo({ left: target * track.clientWidth, behavior: "smooth" });
  }, []);

  if (photos.length === 0) {
    return (
      <div className="flex aspect-square w-full flex-col items-center justify-center gap-3 rounded-2xl border border-gray-100 bg-[#f0f2f4]">
        <Icon name="image" className="text-[72px] text-gray-300" />
        <p className="text-sm text-neutral-text-secondary">Фото нет</p>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="relative aspect-square w-full overflow-hidden rounded-2xl border border-gray-100 bg-[#f0f2f4]">
        <div
          ref={trackRef}
          className="flex size-full snap-x snap-mandatory overflow-x-auto overscroll-x-contain [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {photos.map((photo, i) => (
            <div key={photo.url} className="size-full shrink-0 basis-full snap-center">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={photo.url}
                // Подпись у каждого снимка: остальные — тоже товар, а не украшение,
                // и поиск по картинкам без подписи их не понимает.
                alt={i === 0 ? alt : `${alt} — фото ${i + 1}`}
                // Первый снимок нужен сразу, остальные — когда до них долистают.
                // Первый же — самый крупный элемент экрана (LCP): браузер должен
                // поставить его впереди скриптов и шрифтов.
                loading={i === 0 ? "eager" : "lazy"}
                fetchPriority={i === 0 ? "high" : "auto"}
                className="size-full object-contain"
              />
            </div>
          ))}
        </div>

        {photos.length > 1 ? (
          <span className="pointer-events-none absolute bottom-3 right-3 rounded-full bg-black/55 px-2.5 py-1 text-xs font-bold tabular-nums text-white backdrop-blur-sm">
            {index + 1} / {photos.length}
          </span>
        ) : null}

        {!phone && photos.length > 1 ? (
          <>
            <Arrow
              side="left"
              disabled={index === 0}
              onClick={() => goTo(index - 1)}
            />
            <Arrow
              side="right"
              disabled={index === photos.length - 1}
              onClick={() => goTo(index + 1)}
            />
          </>
        ) : null}
      </div>

      {!phone && photos.length > 1 ? (
        <div className="flex gap-2 overflow-x-auto pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {photos.map((photo, i) => (
            <button
              key={photo.url}
              type="button"
              onClick={() => goTo(i)}
              aria-label={`Фото ${i + 1}`}
              aria-current={i === index}
              className={`size-16 shrink-0 overflow-hidden rounded-lg border-2 transition-colors duration-fast ease-out ${
                i === index ? "border-primary" : "border-gray-200 hover:border-primary/60"
              }`}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={photo.thumbnail}
                alt=""
                loading="lazy"
                className="size-full object-cover"
              />
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function Arrow({
  side,
  disabled,
  onClick,
}: {
  side: "left" | "right";
  disabled: boolean;
  onClick: () => void;
}) {
  // Сравнение вынесено в переменную не для красоты: сборщик имён значков
  // (`scripts/generate-icons.mjs`) забирает из `name={…}` все строки подряд, и
  // с `side === "left"` прямо в атрибуте он шёл искать контур с именем `left`.
  const back = side === "left";
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={back ? "Предыдущее фото" : "Следующее фото"}
      className={`absolute top-1/2 flex size-9 -translate-y-1/2 items-center justify-center rounded-full bg-white/90 text-neutral-text-secondary shadow-md backdrop-blur transition-[opacity,background-color,scale] duration-fast ease-out hover:bg-white active:scale-95 disabled:pointer-events-none disabled:opacity-0 ${
        back ? "left-3" : "right-3"
      }`}
    >
      <Icon name={back ? "chevron_left" : "chevron_right"} className="text-xl" />
    </button>
  );
}
