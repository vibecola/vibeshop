import { ICON_PATHS } from "./paths.generated";

/**
 * Подменяет шрифтовые значки на инлайновый SVG в готовой строке HTML.
 *
 * Нужно ровно одному потребителю — длинным юридическим документам из
 * src/content/legal. Там значок записан лигатурой
 * (`<span class="material-symbols-outlined">arrow_back</span>`), и до приезда
 * шрифта на его месте пусто, а после таймаута font-display видно само слово.
 *
 * Почему заменой на рендере, а не правкой файлов. Строки в content/legal
 * перенесены из шаблонов Jinja символ в символ, и правило из CLAUDE.md прямое:
 * их не перепечатывают руками. Кодмод избавил бы от ручной правки, но вписал бы
 * в них геометрию контуров — 50 копий путей, которые молча устареют при
 * следующем бампе @material-symbols/svg-400, и никакой сверкой этого уже не
 * поймать. Здесь же источник правды один — ICON_PATHS, — а документы остаются
 * дословно теми, что были перенесены.
 *
 * Цена — один проход регулярным выражением по строке. Все страницы с этими
 * документами пререндерятся, так что проход случается на сборке, а не на
 * запросе.
 *
 * Имя, которого нет в карте, оставляется лигатурой как было: шрифт объявлен
 * и на этих страницах, так что значок нарисуется по-старому. Пропажа значка
 * была бы хуже опоздавшего.
 */

const ICON_SPAN = /<span class="material-symbols-outlined"([^>]*)>([a-z0-9_]+)<\/span>/g;

export function inlineHtmlIcons(html: string): string {
  return html.replace(ICON_SPAN, (span, attrs: string, name: string) => {
    const path = ICON_PATHS[name as keyof typeof ICON_PATHS];
    if (!path) return span;

    // Атрибуты исходного span переносятся как есть: там aria-hidden, а в одном
    // месте ещё и style с размером. Размер и цвет по-прежнему приходят из CSS
    // документа — width/height в 1em и fill: currentColor для того и стоят.
    return (
      `<svg class="material-symbols-outlined"${attrs} focusable="false"` +
      ` width="1em" height="1em" viewBox="0 -960 960 960" fill="currentColor">` +
      `<path d="${path}"/></svg>`
    );
  });
}
