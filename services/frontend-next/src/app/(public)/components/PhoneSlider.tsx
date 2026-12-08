"use client";

import type { StaticImageData } from "next/image";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { Icon } from "@/components/icons";
import { matchReducedMotion } from "@/lib/motion";

import { Shot } from "./Shot";

/**
 * Карусель скриншотов приложения — порт второй части static/js/home-beta.js.
 *
 * Бесконечность сделана клонами: по два слайда с каждого края, а когда лента
 * доезжает до клона, позиция мгновенно и без анимации переставляется на
 * настоящий слайд. Поэтому позиция считается по измерениям DOM
 * (`offsetLeft`/`clientWidth`), а не по индексу: ширина колонки задана в
 * процентах и на разных экранах разная.
 *
 * Трансформацию ставим напрямую в стиль узла, а не через состояние React: за
 * переход отвечает CSS, и лишний рендер посреди анимации только сбивал бы её.
 * В состоянии живёт то, что видно глазом, — активный слайд, точки и пауза.
 */

const AUTOPLAY_DELAY = 3200;
// Чуть больше 0.45s перехода из home.css: страховка на случай, если
// transitionend не придёт (свёрнутая вкладка, прерванная анимация).
const LOOP_GUARD = 520;
const CLONES = 2;

export type PhoneSlide = {
  src: StaticImageData;
  alt: string;
  shot: string;
  caption: string;
  /** С этого слайда начинается показ — он оказывается в центре на широком экране. */
  first?: boolean;
};

/**
 * Ширина слота в вёрстке — `.home-phone-sm` из home.css. Активный слайд
 * увеличен до 1.28 трансформацией, а она размер в разметке не меняет: браузер
 * выбирал бы вариант под 244px и растягивал его, поэтому просим сразу
 * 244 × 1.28 ≈ 312px, иначе центральный (самый заметный) мокап мылит.
 */
const SLIDE_SIZES = "312px";

export function PhoneSlider({ slides }: { slides: PhoneSlide[] }) {
  const ordered = useMemo(() => {
    const at = slides.findIndex((slide) => slide.first);
    return at > 0 ? [slides[at], ...slides.filter((_, i) => i !== at)] : slides;
  }, [slides]);
  const count = ordered.length;

  const track = useMemo(
    () => [...ordered.slice(-CLONES), ...ordered, ...ordered.slice(0, CLONES)],
    [ordered],
  );

  const [index, setIndex] = useState(CLONES);
  const [paused, setPaused] = useState(false);
  const [status, setStatus] = useState("");

  const sliderRef = useRef<HTMLDivElement | null>(null);
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const trackRef = useRef<HTMLDivElement | null>(null);
  const slideRefs = useRef<Array<HTMLDivElement | null>>([]);
  const pointerStart = useRef<{ x: number; y: number } | null>(null);

  const indexRef = useRef(CLONES);
  const jumpRef = useRef(true); // первая установка позиции — без анимации
  const animatingRef = useRef(false);
  const pausedRef = useRef(false);
  const visibleRef = useRef(false);
  const reducedRef = useRef(false);
  const loopTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const autoplayTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const control = useMemo(() => {
    function applyTransform(target: number, animate: boolean) {
      const viewport = viewportRef.current;
      const trackEl = trackRef.current;
      const slide = slideRefs.current[target];
      if (!viewport || !trackEl || !slide) return;

      const left = viewport.clientWidth / 2 - (slide.offsetLeft + slide.offsetWidth / 2);
      const shouldAnimate = animate && !reducedRef.current;
      trackEl.classList.toggle("is-static", !shouldAnimate);
      trackEl.style.transform = `translate3d(${left}px, 0, 0)`;

      if (!shouldAnimate) {
        // Перерасчёт стилей до снятия класса: иначе браузер склеит оба
        // изменения в один кадр и перескок всё-таки поедет анимацией.
        void trackEl.offsetWidth;
        requestAnimationFrame(() => trackEl.classList.remove("is-static"));
      }
    }

    function announce(target: number) {
      const original = ((target - CLONES) % count + count) % count;
      const slide = ordered[original];
      setStatus(`Фото ${original + 1} из ${count}${slide ? `: ${slide.caption}` : ""}`);
    }

    function setTrackIndex(next: number, animate: boolean) {
      indexRef.current = next;
      jumpRef.current = !animate;
      setIndex(next);
    }

    function normalizeLoop() {
      clearTimeout(loopTimer.current);
      if (indexRef.current === CLONES - 1) {
        setTrackIndex(count + CLONES - 1, false);
      } else if (indexRef.current === count + CLONES) {
        setTrackIndex(CLONES, false);
      }
      animatingRef.current = false;
    }

    function move(direction: number, shouldAnnounce: boolean) {
      if (animatingRef.current) return;
      const next = indexRef.current + direction;
      animatingRef.current = !reducedRef.current;
      setTrackIndex(next, true);
      if (shouldAnnounce) announce(next);
      if (animatingRef.current) {
        clearTimeout(loopTimer.current);
        loopTimer.current = setTimeout(normalizeLoop, LOOP_GUARD);
      } else {
        normalizeLoop();
      }
    }

    function goTo(original: number) {
      if (animatingRef.current || original < 0 || original >= count) return;
      const next = original + CLONES;
      animatingRef.current = !reducedRef.current;
      setTrackIndex(next, true);
      announce(next);
      if (animatingRef.current) {
        clearTimeout(loopTimer.current);
        loopTimer.current = setTimeout(normalizeLoop, LOOP_GUARD);
      } else {
        normalizeLoop();
      }
    }

    function stopAutoplay() {
      clearTimeout(autoplayTimer.current);
      autoplayTimer.current = undefined;
    }

    function startAutoplay() {
      stopAutoplay();
      // Скрытая вкладка, невидимая секция и «уменьшить движение» — три причины
      // не крутить ленту впустую.
      if (pausedRef.current || !visibleRef.current || reducedRef.current || document.hidden) return;
      autoplayTimer.current = setTimeout(() => {
        move(1, false);
        startAutoplay();
      }, AUTOPLAY_DELAY);
    }

    /** Ручное действие всегда сбрасывает отсчёт автопрокрутки. */
    function manual(action: () => void) {
      stopAutoplay();
      action();
      startAutoplay();
    }

    return { applyTransform, move, goTo, startAutoplay, stopAutoplay, manual, normalizeLoop };
  }, [count, ordered]);

  useLayoutEffect(() => {
    control.applyTransform(index, !jumpRef.current);
    jumpRef.current = false;
  }, [control, index]);

  useEffect(() => {
    const media = matchReducedMotion();
    reducedRef.current = media.matches;
    const onChange = () => {
      reducedRef.current = media.matches;
      control.startAutoplay();
    };
    media.addEventListener("change", onChange);

    const onVisibility = () => {
      if (document.hidden) control.stopAutoplay();
      else control.startAutoplay();
    };
    document.addEventListener("visibilitychange", onVisibility);

    let resizeTimer: ReturnType<typeof setTimeout>;
    const onResize = () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => control.applyTransform(indexRef.current, false), 120);
    };
    window.addEventListener("resize", onResize);

    const slider = sliderRef.current;
    let observer: IntersectionObserver | undefined;
    if (slider && "IntersectionObserver" in window) {
      observer = new IntersectionObserver(
        (entries) => {
          visibleRef.current = entries[0].isIntersecting;
          if (visibleRef.current) control.startAutoplay();
          else control.stopAutoplay();
        },
        { threshold: 0.25 },
      );
      observer.observe(slider);
    } else {
      visibleRef.current = true;
      control.startAutoplay();
    }

    return () => {
      media.removeEventListener("change", onChange);
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("resize", onResize);
      clearTimeout(resizeTimer);
      observer?.disconnect();
      control.stopAutoplay();
      clearTimeout(loopTimer.current);
    };
  }, [control]);

  if (count < 2) {
    return null;
  }

  const active = ((index - CLONES) % count + count) % count;

  return (
    <div
      className="home-phones-slider"
      ref={sliderRef}
      role="region"
      aria-roledescription="карусель"
      aria-label="Возможности приложения"
      onFocus={() => control.stopAutoplay()}
      onBlur={(event) => {
        // Фокус ушёл наружу — можно крутить дальше; внутрь — нет.
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
          control.startAutoplay();
        }
      }}
    >
      <div className="home-phones-viewport" ref={viewportRef}>
        <div
          className="home-phones-row"
          id="home-phones-track"
          ref={trackRef}
          tabIndex={0}
          aria-label="Скриншоты приложения"
          onTransitionEnd={(event) => {
            if (event.target === trackRef.current && event.propertyName === "transform") {
              control.normalizeLoop();
            }
          }}
          onKeyDown={(event) => {
            if (event.key === "ArrowLeft") {
              event.preventDefault();
              control.manual(() => control.move(-1, true));
            } else if (event.key === "ArrowRight") {
              event.preventDefault();
              control.manual(() => control.move(1, true));
            } else if (event.key === "Home") {
              event.preventDefault();
              control.manual(() => control.goTo(0));
            } else if (event.key === "End") {
              event.preventDefault();
              control.manual(() => control.goTo(count - 1));
            }
          }}
          onPointerDown={(event) => {
            if (!event.isPrimary) return;
            control.stopAutoplay();
            pointerStart.current = { x: event.clientX, y: event.clientY };
          }}
          onPointerUp={(event) => {
            const start = pointerStart.current;
            pointerStart.current = null;
            if (start) {
              const deltaX = event.clientX - start.x;
              const deltaY = event.clientY - start.y;
              // Горизонтальный жест длиннее 40px — листание; всё остальное
              // отдаём странице, иначе карусель крадёт вертикальную прокрутку.
              if (Math.abs(deltaX) > 40 && Math.abs(deltaX) > Math.abs(deltaY)) {
                control.move(deltaX < 0 ? 1 : -1, true);
              }
            }
            control.startAutoplay();
          }}
          onPointerCancel={() => {
            pointerStart.current = null;
            control.startAutoplay();
          }}
        >
          {track.map((slide, position) => {
            const clone = position < CLONES || position >= count + CLONES;
            const original = ((position - CLONES) % count + count) % count;
            return (
              <div
                key={`${slide.src.src}-${position}`}
                ref={(node) => {
                  slideRefs.current[position] = node;
                }}
                className={`home-phone-col${position === index ? " is-active" : ""}`}
                {...(clone
                  ? { "aria-hidden": true as const }
                  : {
                      role: "group",
                      "aria-roledescription": "слайд",
                      "aria-label": `${original + 1} из ${count}`,
                    })}
              >
                <div className="home-phone-sm">
                  <div className="home-phone-sm-screen">
                    <Shot
                      src={slide.src}
                      alt={clone ? "" : slide.alt}
                      caption={slide.shot}
                      sizes={SLIDE_SIZES}
                    />
                  </div>
                </div>
                <div className="home-phone-cap">{slide.caption}</div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="home-phones-controls">
        <button
          className="home-slider-arrow"
          type="button"
          data-slider-prev
          aria-label="Предыдущие изображения"
          aria-controls="home-phones-track"
          onClick={() => control.manual(() => control.move(-1, true))}
        >
          <Icon name="arrow_back" />
        </button>

        <div className="home-slider-dots" aria-label="Выбор страницы слайдера">
          {ordered.map((slide, position) => (
            <button
              key={slide.src.src}
              type="button"
              className={`home-slider-dot${position === active ? " is-active" : ""}`}
              aria-current={position === active ? "true" : "false"}
              aria-label={`Показать фото ${position + 1} из ${count}`}
              onClick={() => control.manual(() => control.goTo(position))}
            />
          ))}
        </div>

        <button
          className="home-slider-pause"
          type="button"
          aria-pressed={paused ? "true" : "false"}
          aria-label={
            paused ? "Возобновить автоматическую прокрутку" : "Приостановить автоматическую прокрутку"
          }
          onClick={() => {
            const next = !pausedRef.current;
            pausedRef.current = next;
            setPaused(next);
            if (next) control.stopAutoplay();
            else control.startAutoplay();
          }}
        >
          <Icon name={paused ? "play_arrow" : "pause"} />
          <span>{paused ? "Продолжить" : "Пауза"}</span>
        </button>

        <span className="sr-only" aria-live="polite">
          {status}
        </span>

        <button
          className="home-slider-arrow"
          type="button"
          data-slider-next
          aria-label="Следующие изображения"
          aria-controls="home-phones-track"
          onClick={() => control.manual(() => control.move(1, true))}
        >
          <Icon name="arrow_forward" />
        </button>
      </div>
    </div>
  );
}
