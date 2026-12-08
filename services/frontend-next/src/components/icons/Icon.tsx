import { ICON_PATHS, type IconName } from "./paths.generated";

export type { IconName };

/**
 * Есть ли у имени контур в карте. Нужен там, где имя приходит из данных, а не
 * из кода: у категорий каталога поле `icon` админ заполняет руками, и
 * опечатку или новое имя тип не поймает. Такой значок рисуется запасным, а не
 * пустым местом. `hasOwnProperty`, а не `in`: иначе прошло бы `constructor`.
 */
export function isIconName(name: string | null | undefined): name is IconName {
  return typeof name === "string" && Object.prototype.hasOwnProperty.call(ICON_PATHS, name);
}

type Props = {
  name: IconName;
  /** Доступное имя. Задано — значок читается скринридером; не задано (по
   *  умолчанию) — прячется от него как оформление рядом с текстом. */
  title?: string;
  className?: string;
  style?: React.CSSProperties;
};

/**
 * Значок Material Symbols инлайновым SVG.
 *
 * Заменяет `<span class="material-symbols-outlined">download</span>`, где имя
 * иконки лежало в разметке текстом, а рисовала его лигатура шрифта. Не доехал
 * шрифт — через таймаут font-display посетитель видел слово `download`;
 * перевела страницу гуглопереводчик — лигатура рассыпалась и получалось то же
 * самое (от этого и оборонялся NoTranslateIcons). Здесь имени в разметке нет:
 * приезжает геометрия вместе с документом, и отдельному запросу неоткуда
 * зависнуть.
 *
 * Инлайн, а не спрайт через `<use href="/static/icons.svg#download">`: спрайт
 * вернул бы отдельный файл, отдельный запрос и отдельный шанс не доехать —
 * только вместо слова осталось бы пустое место.
 *
 * Размер и цвет НЕ задаются здесь намеренно. `width/height: 1em` и
 * `fill: currentColor` означают, что значком по-прежнему управляют те же
 * `font-size` и `color`, что управляли шрифтом, — а их в проекте больше сотни
 * правил (home.css, `<style>`-блоки внутри content/legal, инлайновые
 * `style={{ fontSize: 19 }}`). Классы `material-symbols-outlined msi` оставлены
 * по той же причине: по ним эти правила и находят значок.
 *
 * Обе роли (`aria-hidden` против `role="img"` с `<title>`) разведены явно,
 * потому что у шрифтового варианта разведены не были: `aria-hidden="true"`
 * проставлялся где вспомнили, а где не вспомнили — скринридер читал вслух
 * слово `arrow_back`.
 */
export function Icon({ name, title, className, style }: Props) {
  return (
    <svg
      className={`material-symbols-outlined msi${className ? ` ${className}` : ""}`}
      style={style}
      viewBox="0 -960 960 960"
      width="1em"
      height="1em"
      fill="currentColor"
      role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true}
      focusable="false"
    >
      {title ? <title>{title}</title> : null}
      <path d={ICON_PATHS[name]} />
    </svg>
  );
}
