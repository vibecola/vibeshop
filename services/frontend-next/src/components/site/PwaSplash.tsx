/**
 * Заставка запуска установленного PWA — порт
 * services/frontend/templates/_pwa_splash.html.
 *
 * Показывается ТОЛЬКО когда приложение открыто с домашнего экрана
 * (display-mode: standalone / navigator.standalone). В обычной вкладке класса
 * `.pwa-standalone` нет, и весь блок скрыт стилем.
 *
 * Разметка, стили и логика — серверные и инлайновые, без внешних запросов и без
 * гидратации. Это не экономия: заставка обязана нарисоваться на первом кадре,
 * иначе она не заставка, а вспышка серого экрана посреди запуска. Клиентский
 * компонент с useEffect снимал бы её только после гидратации — то есть уже
 * после того, как под ней всё отрисовано.
 *
 * Снимается по факту загрузки страницы (window.load), а не по таймеру; таймер
 * SPLASH_MAX остаётся предохранителем на случай зависшей сети. Флаг в
 * sessionStorage не даёт заставке мигать на переходах внутри приложения.
 *
 * Снимается классом, а не удалением узла. `#pwa-splash` отрисован React'ом, и
 * скрипт выполняется до гидратации: удалённый узел React не находил на своём
 * месте, объявлял «Hydration failed» и перестраивал всё дерево на клиенте. Вместе
 * с деревом слетали и классы на `<html>`, то есть `pwa-standalone`, от которого
 * стоит нижняя панель кабинета. Заметно это было на каждом повторном открытии
 * публичной страницы в установленном приложении: там узел удалялся сразу.
 * Показ поэтому держится на `pwa-splash-active` — его ставит `PublicRuntime`, и
 * он и так означает «заставка идёт». Узел остаётся в разметке навсегда.
 */
// Класс `.pwa-standalone` ставит ранний инлайновый скрипт в PublicRuntime —
// он выполняется до разбора этого блока, поэтому фон не «моргает» серым.
const STYLE = `
#pwa-splash { display: none; }
html.pwa-standalone.pwa-splash-active #pwa-splash {
  display: flex;
  position: fixed;
  inset: 0;
  z-index: 100000;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  /* Края экрана — один плоский цвет, тот же, что на <html>, в theme-color и
     в манифесте. Тёмный край градиента (#256827) ложился дугой ровно на
     область home indicator и читался как отдельная полоса чужого оттенка:
     заметнее всего в Chrome на iPhone. Свечение теперь гаснет до #2f7d32, не
     доходя ни до верхней, ни до нижней безопасной зоны, поэтому неважно, кто
     красит эту полосу — страница или сам браузер. Значения обязаны совпадать
     с public/pwa/start.html и public/pwa/offline.html: заставку человек видит
     как одну, из скольких бы документов она ни складывалась. */
  padding-top: env(safe-area-inset-top);
  background-color: #2f7d32;
  background-image: radial-gradient(78% 34% at 50% 44%, #45a449 0%, #2f7d32 100%);
  background-repeat: no-repeat;
  font-family: 'PT Sans Caption', system-ui, sans-serif;
}

.pwa-splash__logo-wrap {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 216px;
  height: 216px;
}
.pwa-splash__ring {
  position: absolute;
  width: 100%;
  height: 100%;
  border-radius: 52px;
  border: 2px solid rgba(255, 255, 255, .5);
  animation: pwa-splash-ring 2.4s ease-out .5s infinite;
}
.pwa-splash__ring--2 {
  border-color: rgba(255, 255, 255, .4);
  animation-delay: 1.1s;
}
.pwa-splash__logo {
  position: relative;
  width: 188px;
  height: 188px;
  border-radius: 44px;
  box-shadow: 0 20px 40px rgba(0, 0, 0, .3);
  background: rgba(255, 255, 255, .06);
  animation: pwa-splash-logo .8s cubic-bezier(.22, 1, .36, 1) both;
}
.pwa-splash__word {
  margin-top: 30px;
  color: #fff;
  font-size: 32px;
  font-weight: 800;
  letter-spacing: .5px;
  animation: pwa-splash-word .6s ease .45s both;
}
.pwa-splash__dots {
  position: absolute;
  bottom: calc(64px + env(safe-area-inset-bottom));
  display: flex;
  gap: 9px;
}
.pwa-splash__dots span {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #fff;
  animation: pwa-splash-dots 1.2s ease infinite;
}
.pwa-splash__dots span:nth-child(2) { animation-delay: .2s; }
.pwa-splash__dots span:nth-child(3) { animation-delay: .4s; }
@keyframes pwa-splash-logo {
  0%   { opacity: 0; transform: scale(.72); }
  55%  { opacity: 1; transform: scale(1.04); }
  100% { opacity: 1; transform: scale(1); }
}
@keyframes pwa-splash-ring {
  0%   { opacity: .55; transform: scale(.9); }
  70%  { opacity: 0;   transform: scale(1.5); }
  100% { opacity: 0;   transform: scale(1.5); }
}
@keyframes pwa-splash-word { 0% { opacity: 0; transform: translateY(14px); } 100% { opacity: 1; transform: translateY(0); } }
@keyframes pwa-splash-dots { 0%, 20% { opacity: .25; } 50% { opacity: 1; } 80%, 100% { opacity: .25; } }

@media (prefers-reduced-motion: reduce) {
  .pwa-splash__logo, .pwa-splash__word { animation: none; opacity: 1; transform: none; }
  .pwa-splash__ring, .pwa-splash__dots span { animation: none; }
  .pwa-splash__ring { opacity: 0; }
}
`;

// Отличие от FastAPI-половины ровно одно: там скрипт различал страницы с
// auth-guard.js (ждал события `user-loaded`) и публичные (ждал window.load).
// Здесь заставка живёт только на публичных страницах, поэтому развилки нет.
const SCRIPT = `
(function () {
  if (!document.documentElement.classList.contains('pwa-standalone')) return;

  // Уже показывали в этой сессии — это переход внутри приложения, не мигаем.
  // Синхронно, до DOMContentLoaded, чтобы заставка вообще не мелькнула. Узел не
  // трогаем: его гидратирует React, см. комментарий над компонентом.
  try {
    if (sessionStorage.getItem('pwa_splash_shown')) {
      document.documentElement.classList.remove('pwa-splash-active');
      return;
    }
  } catch (_) {}

  var themeMeta = document.querySelector('meta[name="theme-color"]');
  var prevTheme = window.__PWA_APP_THEME_COLOR__ || (themeMeta ? themeMeta.getAttribute('content') : null);
  if (themeMeta) themeMeta.setAttribute('content', '#2f7d32');

  var SPLASH_MIN = 900;
  var SPLASH_MAX = 8000;
  var shownAt = Date.now();
  var done = false;
  var fallbackTimer;

  function hide() {
    if (done) return;
    done = true;
    if (fallbackTimer) clearTimeout(fallbackTimer);
    try { sessionStorage.setItem('pwa_splash_shown', '1'); } catch (_) {}
    var wait = Math.max(0, SPLASH_MIN - (Date.now() - shownAt));
    setTimeout(function () {
      // Заставка, зелёный фон html и theme-color снимаются одним кадром.
      // Раньше класс pwa-splash-active снимался первым, а сама заставка ещё
      // 0.45 c таяла по opacity: всё это время корень был уже белым, и в
      // safe area под home indicator сквозь полупрозрачную заставку
      // просвечивала белая полоса.
      if (themeMeta && prevTheme !== null) themeMeta.setAttribute('content', prevTheme);
      document.documentElement.classList.remove('pwa-splash-active');
    }, wait);
  }

  if (document.readyState === 'complete') hide();
  else window.addEventListener('load', hide, { once: true });
  fallbackTimer = setTimeout(hide, SPLASH_MAX);
})();
`;

export function PwaSplash() {
  return (
    <>
      <style dangerouslySetInnerHTML={{ __html: STYLE }} />
      <div id="pwa-splash" aria-hidden="true">
        <div className="pwa-splash__logo-wrap">
          <span className="pwa-splash__ring" />
          <span className="pwa-splash__ring pwa-splash__ring--2" />
          {/* Обычный <img>, а не next/image: маленький локальный PWA-ресурс
              должен запрашиваться напрямую и прекешируется service worker. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            className="pwa-splash__logo"
            src="/pwa/splash-logo.png"
            alt="Благоустрой"
            decoding="async"
          />
        </div>
        <div className="pwa-splash__word">Благоустрой</div>
        <div className="pwa-splash__dots">
          <span />
          <span />
          <span />
        </div>
        {/* Блока «не удалось связаться с сервером» здесь нет намеренно. В
            шаблоне FastAPI он показывался, когда дашборд не дождался
            /api/users/me. На публичных страницах ждать нечего: заставка
            снимается по window.load, и состояния «данные не пришли» у неё не
            бывает — показывать кнопку «Повторить» было бы враньём. */}
      </div>
      <script dangerouslySetInnerHTML={{ __html: SCRIPT }} />
    </>
  );
}
