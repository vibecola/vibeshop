"use client";

import type { StaticImageData } from "next/image";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { Icon } from "@/components/icons";
import { matchReducedMotion } from "@/lib/motion";

/**
 * Окно браузера со слайдером экранов кабинета (компания / эксперт / мастер) и
 * лайтбоксом — порт третьей части static/js/home-beta.js.
 *
 * Скриншот кабинета в этой рамке мелкий по определению: это широкий экран,
 * ужатый до колонки. Поэтому по нему можно кликнуть и рассмотреть — лайтбокс
 * тут не украшение, а единственный способ прочитать, что на картинке.
 *
 * Лайтбокс рисуется порталом в body: внутри `.home-browser` у предков есть
 * `overflow: hidden` и свои контексты наложения, и `position: fixed` в них
 * обрезается.
 */

const AUTOPLAY_DELAY = 4500;

/**
 * Картинки здесь — обычный <img>, а не next/image, и это осознанно. Экраны
 * кабинета открываются в лайтбоксе на весь экран, ради него они и нарисованы
 * широкими; срезанный до ширины колонки вариант там нечего было бы
 * рассматривать. Плюс в самом слайдере они и так близки к нужному размеру
 * (2559px исходника против 880px колонки — полтора раза, а не пять, как у
 * мокапов телефонов) и лежат ниже сгиба с lazy, то есть на LCP не влияют.
 *
 * `?v=` больше не нужен: файлы импортируются модулями, и хэш содержимого стоит
 * в имени — тем же способом, что у остальной сборки Next.
 */
export function BrowserSlider({
  label,
  dotsLabel,
  url,
  caption,
  slides,
}: {
  label: string;
  dotsLabel: string;
  url: string;
  caption: string;
  slides: Array<{ src: StaticImageData; alt: string }>;
}) {
  const [index, setIndex] = useState(0);
  const [status, setStatus] = useState("");
  const [lightbox, setLightbox] = useState(false);
  const [mounted, setMounted] = useState(false);

  const sliderRef = useRef<HTMLDivElement | null>(null);
  const imageRefs = useRef<Array<HTMLImageElement | null>>([]);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const openedFrom = useRef(0);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const visibleRef = useRef(true);
  const hoveredRef = useRef(false);
  const lightboxRef = useRef(false);
  const reducedRef = useRef(false);

  // Портал существует только в браузере: на сервере document нет, а рисовать
  // лайтбокс в разметку страницы незачем — он открывается по клику.
  useEffect(() => setMounted(true), []);

  const stop = useCallback(() => {
    clearTimeout(timer.current);
    timer.current = undefined;
  }, []);

  const start = useCallback(() => {
    stop();
    if (lightboxRef.current || !visibleRef.current || reducedRef.current) return;
    if (document.hidden || hoveredRef.current) return;
    if (sliderRef.current?.contains(document.activeElement)) return;
    timer.current = setTimeout(() => setIndex((current) => (current + 1) % slides.length), AUTOPLAY_DELAY);
  }, [slides.length, stop]);

  // Каждая смена кадра перезапускает отсчёт — и когда её сделал таймер, и когда
  // человек нажал стрелку.
  useEffect(() => {
    start();
    return stop;
  }, [index, start, stop]);

  const show = useCallback(
    (next: number, announce: boolean) => {
      const target = (next + slides.length) % slides.length;
      setIndex(target);
      if (announce) setStatus(`Экран ${target + 1} из ${slides.length}`);
    },
    [slides.length],
  );

  useEffect(() => {
    const media = matchReducedMotion();
    reducedRef.current = media.matches;
    const onMotionChange = () => {
      reducedRef.current = media.matches;
      start();
    };
    media.addEventListener("change", onMotionChange);

    const onVisibility = () => (document.hidden ? stop() : start());
    document.addEventListener("visibilitychange", onVisibility);

    const slider = sliderRef.current;
    let observer: IntersectionObserver | undefined;
    if (slider && "IntersectionObserver" in window) {
      observer = new IntersectionObserver(
        (entries) => {
          visibleRef.current = entries[0].isIntersecting;
          if (visibleRef.current) start();
          else stop();
        },
        { threshold: 0.25 },
      );
      observer.observe(slider);
    }

    return () => {
      media.removeEventListener("change", onMotionChange);
      document.removeEventListener("visibilitychange", onVisibility);
      observer?.disconnect();
      stop();
    };
  }, [start, stop]);

  const openLightbox = useCallback(
    (at: number) => {
      stop();
      lightboxRef.current = true;
      openedFrom.current = at;
      setIndex(at);
      setLightbox(true);
    },
    [stop],
  );

  const closeLightbox = useCallback(() => {
    lightboxRef.current = false;
    setLightbox(false);
  }, []);

  // Прокрутка страницы под открытым лайтбоксом — это когда закрываешь его и
  // оказываешься в другом месте страницы. Фокус на закрытии возвращается на ту
  // картинку, с которой лайтбокс открыли, — иначе после Esc он оказывается в
  // начале документа.
  useEffect(() => {
    if (!lightbox) return;
    const openedAt = openedFrom.current;
    document.body.classList.add("home-lightbox-open");
    closeRef.current?.focus();

    return () => {
      document.body.classList.remove("home-lightbox-open");
      imageRefs.current[openedAt]?.focus();
      start();
    };
  }, [lightbox, start]);

  // Отдельно от предыдущего: обработчик стрелок обязан видеть текущий кадр,
  // поэтому пересоздаётся на каждую смену index — а вот возврат фокуса и класс
  // на body при этом трогать нельзя.
  useEffect(() => {
    if (!lightbox) return;

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        closeLightbox();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        show(index - 1, true);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        show(index + 1, true);
      } else if (event.key === "Tab") {
        // Ловушка фокуса: за лайтбоксом лежит вся страница, и без неё Tab уводит
        // читателя экрана в невидимую под ним разметку.
        const controls = dialogRef.current?.querySelectorAll<HTMLElement>("button");
        if (!controls || controls.length === 0) return;
        const first = controls[0];
        const last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };

    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [lightbox, index, closeLightbox, show]);

  const current = slides[index];

  return (
    <div className="home-browser-wrap">
      <div
        className="home-browser"
        ref={sliderRef}
        data-browser-slider
        role="region"
        aria-roledescription="карусель"
        aria-label={label}
        onMouseEnter={() => {
          hoveredRef.current = true;
          stop();
        }}
        onMouseLeave={() => {
          hoveredRef.current = false;
          start();
        }}
        onFocus={stop}
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) start();
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowLeft") {
            event.preventDefault();
            show(index - 1, true);
          } else if (event.key === "ArrowRight") {
            event.preventDefault();
            show(index + 1, true);
          }
        }}
      >
        <div className="home-browser-bar">
          <span className="dot" />
          <span className="dot" />
          <span className="dot" />
          <span className="home-browser-url">{url}</span>
        </div>
        <div className="home-browser-body home-browser-body--slider">
          {slides.map((slide, position) => (
            <div
              key={slide.src.src}
              className={`home-browser-slide${position === index ? " is-active" : ""}`}
              role="group"
              aria-label={`${position + 1} из ${slides.length}`}
              aria-hidden={position === index ? "false" : "true"}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                ref={(node) => {
                  imageRefs.current[position] = node;
                }}
                src={slide.src.src}
                alt={slide.alt}
                loading="lazy"
                decoding="async"
                role="button"
                tabIndex={position === index ? 0 : -1}
                aria-label={`Увеличить: ${slide.alt}`}
                onClick={() => openLightbox(position)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    openLightbox(position);
                  }
                }}
              />
            </div>
          ))}

          <button
            className="home-browser-arrow home-browser-arrow--prev"
            type="button"
            aria-label="Предыдущий экран"
            onClick={() => show(index - 1, true)}
          >
            <Icon name="arrow_back" />
          </button>

          <div className="home-browser-dots" aria-label={dotsLabel}>
            {slides.map((slide, position) => (
              <button
                key={slide.src.src}
                type="button"
                className={`home-browser-dot${position === index ? " is-active" : ""}`}
                aria-current={position === index ? "true" : "false"}
                aria-label={`Показать экран ${position + 1} из ${slides.length}`}
                onClick={() => show(position, true)}
              />
            ))}
          </div>

          <span className="sr-only" aria-live="polite">
            {status}
          </span>

          <button
            className="home-browser-arrow home-browser-arrow--next"
            type="button"
            aria-label="Следующий экран"
            onClick={() => show(index + 1, true)}
          >
            <Icon name="arrow_forward" />
          </button>
        </div>
      </div>
      <div className="home-browser-cap">{caption}</div>

      {mounted && lightbox
        ? createPortal(
            <div
              className="home-image-lightbox"
              ref={dialogRef}
              role="dialog"
              aria-modal="true"
              aria-label="Увеличенное изображение"
              onClick={(event) => {
                // Клик мимо картинки — по фону — закрывает: это привычнее, чем
                // искать крестик.
                if (event.target === event.currentTarget) closeLightbox();
              }}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={current.src.src} alt={current.alt} onClick={closeLightbox} />
              <button
                type="button"
                className="home-image-lightbox-close"
                aria-label="Закрыть увеличенное изображение"
                ref={closeRef}
                onClick={closeLightbox}
              >
                <Icon name="close" />
              </button>
              <button
                type="button"
                className="home-image-lightbox-arrow home-image-lightbox-prev"
                aria-label="Предыдущее изображение"
                onClick={() => show(index - 1, true)}
              >
                <Icon name="arrow_back" />
              </button>
              <div className="home-image-lightbox-progress">
                <div className="home-image-lightbox-dots" aria-label="Выбор увеличенного изображения">
                  {slides.map((slide, position) => (
                    <button
                      key={slide.src.src}
                      type="button"
                      className={`home-image-lightbox-dot${position === index ? " is-active" : ""}`}
                      aria-current={position === index ? "true" : "false"}
                      aria-label={`Показать увеличенное изображение ${position + 1} из ${slides.length}`}
                      onClick={() => show(position, true)}
                    />
                  ))}
                </div>
                <span aria-live="polite">
                  {index + 1} / {slides.length}
                </span>
              </div>
              <button
                type="button"
                className="home-image-lightbox-arrow home-image-lightbox-next"
                aria-label="Следующее изображение"
                onClick={() => show(index + 1, true)}
              >
                <Icon name="arrow_forward" />
              </button>
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
