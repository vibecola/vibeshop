"use client";

import { useEffect, useRef, useState } from "react";

import { Icon } from "@/components/icons";

/**
 * Плашка согласия на cookie (152-ФЗ) — порт нижней части
 * services/frontend/templates/base.html вместе с
 * services/frontend/static/js/cookie-consent.js.
 *
 * Ключ в localStorage остался прежним (`cookie_consent_accepted`): посетитель,
 * принявший cookie ещё на погашенной половине FastAPI, не должен видеть плашку
 * снова.
 *
 * Задержка перед показом та же, что была: плашка, выехавшая одновременно с
 * первым кадром, читается как часть страницы, а не как уведомление.
 *
 * **Свою высоту плашка публикует в `--cookie-banner-h`.** Она `fixed` и лежит
 * поверх страницы, то есть на телефоне закрывает нижние ~100px — а там у форм
 * авторизации кнопка отправки. Прокруткой это не обходится: на коротком экране
 * страница помещается целиком, прокручивать нечего, и кнопка оказывается
 * недостижимой. Переменную читает `AuthShell`; кто её не читает, ведёт себя как
 * прежде. Измеренная высота, а не константа: текст переносится по-разному на
 * разной ширине, и записанное рядом число разошлось бы с вёрсткой на первом же
 * телефоне.
 */

const STYLE = `
#cookie-consent-banner {
  position: fixed;
  bottom: 0;
  left: 0;
  right: 0;
  z-index: 9999;
  padding: 0 1rem calc(1rem + env(safe-area-inset-bottom));
  transform: translateY(calc(100% + 1.5rem));
  transition: transform 0.4s cubic-bezier(0.16, 1, 0.3, 1);
  pointer-events: none;
}
#cookie-consent-banner.cookie-consent--visible {
  transform: translateY(0);
  pointer-events: auto;
}
#cookie-consent-banner.cookie-consent--hidden {
  transform: translateY(calc(100% + 1.5rem));
  pointer-events: none;
}
.cookie-consent__inner {
  display: flex;
  align-items: flex-start;
  gap: 0.875rem;
  max-width: 56rem;
  margin: 0 auto;
  background: #ffffff;
  border: 1px solid #dbe0e6;
  border-radius: 0.75rem;
  padding: 1rem 1.25rem;
  box-shadow: 0 8px 32px rgba(17, 20, 24, 0.10), 0 1px 4px rgba(17, 20, 24, 0.06);
}
.cookie-consent__icon {
  flex-shrink: 0;
  font-size: 22px;
  color: #137fec;
  margin-top: 1px;
}
.cookie-consent__body {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 1rem;
  flex-wrap: wrap;
}
.cookie-consent__text {
  flex: 1;
  min-width: 200px;
  font-size: 0.8125rem;
  line-height: 1.5;
  color: #617589;
  margin: 0;
}
.cookie-consent__text abbr {
  text-decoration: underline dotted;
  cursor: help;
}
.cookie-consent__link {
  color: #137fec;
  text-decoration: underline;
}
.cookie-consent__link:hover {
  color: #0b5ed7;
}
.cookie-consent__actions {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-shrink: 0;
}
.cookie-consent__btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 2.25rem;
  padding: 0 1rem;
  border-radius: 0.5rem;
  font-family: 'PT Sans Caption', sans-serif;
  font-size: 0.8125rem;
  font-weight: 700;
  white-space: nowrap;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease, border-color 0.15s ease, transform 0.1s ease;
  text-decoration: none;
  border: 1.5px solid transparent;
}
.cookie-consent__btn:active {
  transform: scale(0.97);
}
.cookie-consent__btn--primary {
  background: #137fec;
  border-color: #137fec;
  color: #ffffff;
}
.cookie-consent__btn--primary:hover {
  background: #0b5ed7;
  border-color: #0b5ed7;
}
/*
 * Телефон. Плашка в полном виде занимала четверть первого экрана и закрывала
 * на карточке товара цену и «Позвонить» (аудит 2026-12-04, 375×812). Текст
 * тот же — это формулировка по 152-ФЗ, — меняется только вёрстка: без иконки,
 * кнопка в строку с текстом, мельче шрифт и поля. Около 90px вместо ~170.
 */
@media (max-width: 600px) {
  #cookie-consent-banner {
    padding: 0 0.5rem calc(0.5rem + env(safe-area-inset-bottom));
  }
  .cookie-consent__inner {
    padding: 0.625rem 0.75rem;
    gap: 0.625rem;
    border-radius: 0.625rem;
  }
  .cookie-consent__icon {
    display: none;
  }
  .cookie-consent__body {
    flex-wrap: nowrap;
    gap: 0.625rem;
  }
  .cookie-consent__text {
    min-width: 0;
    font-size: 0.75rem;
    line-height: 1.4;
  }
  .cookie-consent__btn {
    height: 2.75rem;
    padding: 0 0.875rem;
  }
}
`;

const STORAGE_KEY = "cookie_consent_accepted";
const SHOW_DELAY = 600;

export function CookieConsent() {
  const [state, setState] = useState<"idle" | "visible" | "hidden">("idle");
  const bannerRef = useRef<HTMLDivElement | null>(null);

  // Высота плашки уезжает в переменную документа, пока плашка на экране.
  useEffect(() => {
    const root = document.documentElement;
    const clear = () => root.style.removeProperty("--cookie-banner-h");
    if (state !== "visible") {
      clear();
      return;
    }
    const element = bannerRef.current;
    if (!element) return;

    const publish = () => {
      root.style.setProperty("--cookie-banner-h", `${Math.ceil(element.offsetHeight)}px`);
    };
    publish();
    // Поворот экрана и появление клавиатуры меняют перенос текста, а с ним и
    // высоту: одного замера при показе мало.
    const observer = new ResizeObserver(publish);
    observer.observe(element);
    return () => {
      observer.disconnect();
      clear();
    };
  }, [state]);

  useEffect(() => {
    // localStorage читаем в эффекте, а не при рендере: на сервере его нет, и
    // разметка обязана совпасть с первым клиентским кадром.
    try {
      if (localStorage.getItem(STORAGE_KEY)) return;
    } catch {
      // Приватный режим может запретить доступ — тогда просто покажем плашку.
    }
    const timer = setTimeout(() => setState("visible"), SHOW_DELAY);
    return () => clearTimeout(timer);
  }, []);

  function accept() {
    try {
      localStorage.setItem(STORAGE_KEY, "1");
    } catch {
      // Не смогли запомнить — плашка вернётся на следующей странице. Это лучше,
      // чем уронить обработчик и оставить кнопку «Принять» неработающей.
    }
    setState("hidden");
  }

  return (
    <>
      <div
        id="cookie-consent-banner"
        ref={bannerRef}
        className={
          state === "visible"
            ? "cookie-consent--visible"
            : state === "hidden"
              ? "cookie-consent--hidden"
              : undefined
        }
        role="dialog"
        aria-label="Уведомление об использовании файлов cookie"
        aria-live="polite"
      >
        <div className="cookie-consent__inner">
          <Icon name="cookie" className="cookie-consent__icon" />
          <div className="cookie-consent__body">
            <p className="cookie-consent__text">
              Мы используем файлы cookie в соответствии с{" "}
              <abbr title="Федеральный закон от 27.07.2006 № 152-ФЗ «О персональных данных»">
                152‑ФЗ
              </abbr>
              . Продолжая пользоваться сайтом, вы соглашаетесь с нашей{" "}
              <a href="/privacy" className="cookie-consent__link">
                Политикой конфиденциальности
              </a>
              .
            </p>
            <div className="cookie-consent__actions">
              <button
                id="cookie-consent-accept"
                className="cookie-consent__btn cookie-consent__btn--primary"
                type="button"
                onClick={accept}
              >
                Принять
              </button>
            </div>
          </div>
        </div>
      </div>
      <style dangerouslySetInnerHTML={{ __html: STYLE }} />
    </>
  );
}
