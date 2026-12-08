import { PROMPT_EVENT, PROMPT_SLOT } from "@/lib/pwa-install";

/**
 * Ловит системное окно установки, пока его ещё можно поймать.
 *
 * `beforeinstallprompt` браузер присылает один раз на документ и вскоре после
 * загрузки. Шторка установки живёт на `/account`, куда человек приходит
 * клиентским переходом через минуту: слушатель, повешенный её эффектом,
 * событие уже не застал бы, и вместо одной кнопки «Установить» человек читал бы
 * шаги через меню браузера. Поэтому слушатель ставит инлайновый скрипт в теле
 * корневого layout, а событие лежит в `window` до востребования.
 *
 * `preventDefault` не зовётся намеренно: он гасит собственную плашку Chrome
 * «Установить приложение», а отбирать её у тех, кто до шторки не дойдёт,
 * незачем. Отложенный вызов `prompt()` работает и без него.
 *
 * `appinstalled` стирает событие: повторно его показать нельзя, а кнопка,
 * которая ничего не делает, хуже отсутствующей.
 */
const SNIPPET = `
window.addEventListener('beforeinstallprompt', function (event) {
  window.${PROMPT_SLOT} = event;
  window.dispatchEvent(new Event('${PROMPT_EVENT}'));
});
window.addEventListener('appinstalled', function () {
  window.${PROMPT_SLOT} = null;
  document.documentElement.classList.add('pwa-installed');
  window.dispatchEvent(new Event('${PROMPT_EVENT}'));
});
`;

export function InstallPromptCapture() {
  return <script dangerouslySetInnerHTML={{ __html: SNIPPET }} />;
}
