/**
 * Общая обвязка публичных страниц — порт `<head>` из
 * services/frontend/templates/base.html.
 *
 * Своего кода здесь осталось три инлайновых куска, и каждый обязан выполниться
 * до гидратации, иначе он бессмысленен: отметка запуска в установленном PWA
 * (иначе заставка моргает серым первым кадром), регистрация service worker и
 * ничего больше. Всё остальное поведение публичных страниц переехало в React.
 *
 * api.js и utils.js больше не подключаются — их работу делают
 * `src/lib/auth-client.ts` и `<NoTranslateIcons />`. Сбор ошибок выполняет
 * установленный `@sentry/nextjs`, поэтому отдельный браузерный бандл не нужен.
 */
import {
  UMAMI_RECORDER_URL,
  UMAMI_SCRIPT_URL,
  UMAMI_TRACKED_HOST,
  UMAMI_WEBSITE_ID,
} from "@/lib/env";
import { SERVICE_WORKER_URL } from "@/lib/offline-pages";

// Первый фон HTML в standalone-режиме. Он объявлен до скрипта, который ставит
// классы, поэтому safe area и прозрачный корень никогда не показывают белую
// полосу между системным launch screen и разметкой заставки.
const EARLY_STYLE = `
html.pwa-standalone.pwa-splash-active,
html.pwa-standalone.pwa-splash-active body {
  background: #2f7d32;
}
`;

// Ранний скрипт: готовит заставку до её разбора, чтобы она не «моргала» серым
// первым кадром.
//
// Установлено ли приложение, здесь больше не спрашивают: ответ уже стоит
// классом на `<html>` — его ставит `StandaloneFlag` первым в теле корневого
// layout, и делает это двумя сигналами сразу. Своя копия вопроса тут отвечала
// иначе, чем `globals.css`, и половины сайта из-за этого расходились.
const EARLY = `
if (document.documentElement.classList.contains('pwa-standalone')) {
  var pwaSplashShown = false;
  try {
    pwaSplashShown = !!sessionStorage.getItem('pwa_splash_shown');
  } catch (_) {}
  if (!pwaSplashShown) {
    document.documentElement.classList.add('pwa-splash-active');
    var appThemeMeta = document.querySelector('meta[name="theme-color"]');
    if (appThemeMeta) {
      window.__PWA_APP_THEME_COLOR__ = appThemeMeta.getAttribute('content');
      appThemeMeta.setAttribute('content', '#2f7d32');
    }
  }
}
`;

// Service worker: офлайн-заглушка навигации (своя страница вместо системной
// «Нет подключения к интернету»). Отдаётся с корня маршрутом `app/sw.js`,
// чтобы scope был "/".
const SERVICE_WORKER = `
if ('serviceWorker' in navigator) {
  // Не ждём window.load: медленная картинка или внешний скрипт не должны
  // откладывать установку кешированного стартового shell.
  navigator.serviceWorker.register('${SERVICE_WORKER_URL}').catch(function () {});
}
`;

export function PublicRuntime() {
  return (
    <>
      <style dangerouslySetInnerHTML={{ __html: EARLY_STYLE }} />
      <script dangerouslySetInnerHTML={{ __html: EARLY }} />
      <script dangerouslySetInnerHTML={{ __html: SERVICE_WORKER }} />
      {UMAMI_SCRIPT_URL && UMAMI_WEBSITE_ID ? (
        <script
          defer
          src={UMAMI_SCRIPT_URL}
          data-website-id={UMAMI_WEBSITE_ID}
          data-performance="true"
          data-domains={UMAMI_TRACKED_HOST}
        />
      ) : null}
      {/* Рекордер — тепловые карты кликов и прокрутки. В кабинетах его ставит
          `TrackerScripts recorder`, в админке его нет. `data-domains` ему не
          нужен: без сессии трекера, которую тег выше заводит только на хосте
          сайта, рекордер ничего не шлёт. По той же причине молчит и браузер
          с `umami.disabled`. */}
      {UMAMI_RECORDER_URL && UMAMI_WEBSITE_ID ? (
        <script defer src={UMAMI_RECORDER_URL} data-website-id={UMAMI_WEBSITE_ID} />
      ) : null}
    </>
  );
}
