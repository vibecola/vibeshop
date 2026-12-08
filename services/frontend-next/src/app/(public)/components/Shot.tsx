import Image, { type StaticImageData } from "next/image";

import { Icon, type IconName } from "@/components/icons";

/**
 * Скриншот приложения в «телефоне» или в окне браузера.
 *
 * Под картинкой лежит подпись-заглушка: если файл не доехал, на его месте
 * остаётся не пустой прямоугольник, а объяснение, что здесь должно быть.
 * Прячет отвалившуюся картинку общий обработчик из ShotFallbackScript — в
 * шаблоне это был атрибут onerror у каждого <img>, но React такой атрибут не
 * отдаёт в HTML, а ждать гидратации нельзя: событие `error` прилетает раньше.
 * next/image рендерит обычный <img> и переносит на него className, так что
 * обработчик продолжает находить картинку по `.home-shot-img`.
 *
 * next/image, а не голый <img>, — и это смена решения. Раньше файлы лежали в
 * общем томе frontend-static, куда оптимизатор Next не дотягивается, поэтому
 * обёртка только добавила бы запрос. Теперь исходники переехали в этот сервис
 * (src/images/home) и импортируются модулями — оптимизатор их видит, и разница
 * принципиальная: мокапы нарисованы 1313×2674, а показаны в колонке шириной
 * 232px, то есть впятеро мельче. Голый <img> гонит по проводу все 190 КБ
 * оригинала; next/image отдаёт вариант под фактическую ширину и DPR экрана —
 * порядка 30 КБ. На медленном мобильном 4G это и была основная часть LCP.
 *
 * Версия статики больше не нужна пропом: у импортированного файла хэш
 * содержимого вшит в имя самим сборщиком, и /_next/ отдаётся `immutable` — то,
 * ради чего к ссылкам на /static/ вручную приписывался `?v=`.
 *
 * `fill`, а не width/height: разметка у мокапа уже есть — контейнер держит
 * пропорцию через aspect-ratio, а `.home-shot-img` растянут по нему абсолютом.
 * `sizes` обязателен именно здесь: без него браузер считает картинку шириной
 * во весь вьюпорт и выбирает из srcset самый большой вариант, то есть вся
 * экономия пропадает.
 */
export function Shot({
  src,
  alt,
  caption,
  icon = "wallpaper",
  priority = false,
  sizes,
}: {
  src: StaticImageData;
  alt: string;
  caption: string;
  icon?: IconName;
  /** LCP-картинка страницы. Даёт preload с правильным srcset и снимает lazy. */
  priority?: boolean;
  /** Фактическая ширина слота в вёрстке — из неё браузер выбирает вариант. */
  sizes: string;
}) {
  return (
    <div className="home-shot">
      <Image
        className="home-shot-img"
        src={src}
        alt={alt}
        fill
        sizes={sizes}
        priority={priority}
      />
      <Icon name={icon} />
      <span className="home-shot-txt">{caption}</span>
    </div>
  );
}

/**
 * Один обработчик на все скриншоты вместо onerror у каждого.
 *
 * Слушатель в фазе перехвата: событие `error` у <img> не всплывает, поэтому
 * обычный делегированный обработчик на document его не увидит. Ставить тег
 * нужно выше первой картинки — иначе ошибка загрузки успеет случиться до того,
 * как слушатель появится.
 */
export function ShotFallbackScript() {
  return (
    <script
      dangerouslySetInnerHTML={{
        __html:
          "document.addEventListener('error', function (e) {" +
          "  var t = e.target;" +
          "  if (t && t.classList && t.classList.contains('home-shot-img')) t.hidden = true;" +
          "}, true);",
      }}
    />
  );
}
