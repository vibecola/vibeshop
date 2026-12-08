import type { Metadata, Viewport } from "next";
import { InstallPromptCapture } from "@/components/pwa-install/InstallPromptCapture";
import { StandaloneFlag } from "@/components/site/StandaloneFlag";
import { SITE_ORIGIN } from "@/lib/env";
import { FAVICON } from "@/lib/site-icons";
import "./globals.css";

export const metadata: Metadata = {
  // metadataBase делает относительные адреса в og:image абсолютными. Без него
  // Next подставит localhost.
  metadataBase: new URL(SITE_ORIGIN),
  title: {
    default: "Благоустрой",
    template: "%s — Благоустрой",
  },
  // Значок объявлен в КОРНЕВОМ layout, а не только у публичной половины, по
  // той же причине, что и `viewport-fit=cover` ниже: страницы кабинета и
  // админки лежат под этим layout, а не в группе `(public)`, и объявленное
  // только там до них не доезжает. Пока ссылка стояла в одной публичной
  // оболочке, ни одна страница кабинета и ни один из тридцати с лишним
  // экранов админки не отдавали `<link rel="icon">` вовсе. Заметно это
  // стало ровно тогда, когда эти разделы переехали сюда с половины на Jinja,
  // где значок стоял в base.html и доставался им даром.
  icons: { icon: FAVICON },
  // Safari на iOS сам оборачивает похожие на телефон числа в `<a href="tel:">`
  // ещё до гидрации — ИНН и ОГРНИП в подвале, цифры на экранах админки. Текстовый
  // узел в DOM перестаёт совпадать с серверным, и React бросает #418, после
  // чего перерисовывает дерево на клиенте. Настоящие телефоны на сайте и так
  // стоят явными ссылками `tel:`, автоматическая разметка им не нужна.
  formatDetection: { telephone: false },
};

/**
 * `viewport-fit=cover` объявлен здесь, а не только у публичной половины.
 *
 * Без него `env(safe-area-inset-*)` равен нулю — не «примерно нулю», а ровно
 * нулю, — и любой отступ, посчитанный от него, молча не делает ничего. Пока это
 * объявление стояло только в `(public)/layout.tsx`, кабинет получал нули: его
 * страницы (`/orders`, `/analytics`, `/products`, `/account`, `/expert/*`,
 * `/admin/*`) лежат под корневым layout, а не в группе. Нижняя панель на
 * iPhone упиралась бы в домашнюю полосу, хотя отступ под неё в коде написан.
 *
 * Манифест объявляет `display: "standalone"`, то есть установленное приложение
 * рисуется во весь экран и безопасные зоны у него настоящие. Значения совпадают
 * с публичными намеренно: разные viewport у соседних страниц одного сайта — это
 * прыжок вёрстки на переходе между половинами.
 */
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    /* `suppressHydrationWarning` — не глушилка на всякий случай. Классы
       `pwa-standalone` и `pwa-splash-active` на корне ставят инлайновые скрипты
       (`StandaloneFlag`, `PublicRuntime`) до гидратации, намеренно: иначе
       нижняя панель и заставка встали бы на место только после первого кадра.
       Сервер про установленное приложение ничего не знает, и без этого флага
       React в установленном приложении ругался на `className` на каждой
       странице. Действует флаг только на атрибуты этого одного элемента. */
    <html lang="ru" data-scroll-behavior="smooth" suppressHydrationWarning>
      <head>
        {/* Иконочного шрифта здесь больше нет. Он нужен только тем экранам,
            которые ещё рисуют значки лигатурами (кабинет, заказы, админка), и
            preload вместе с выводом из перевода уехали к ним — в FontIcons,
            который подключают CabinetShell и AdminShell. На публичной половине
            значки инлайновым SVG, и 93 КБ шрифта там качались впустую. */}
        {/* Текстовый шрифт, кириллический блок обоих начертаний. Без preload
            браузер узнаёт о нём только когда дочитает globals.css до
            @font-face, а тот сам ждёт своей очереди в <head> — в проде это
            стоило 660 мс до старта загрузки на цепочке из Lighthouse.

            Предзагружаются ровно эти два файла из десяти. latin приедет сам:
            он нужен цифрам и пунктуации, то есть обнаружится при первой же
            вёрстке текста, когда CSS уже разобран. Остальные блоки —
            latin-ext, cyrillic-ext, misc — на русской странице не нужны вовсе,
            и preload на них означал бы скачивать их всем и всегда, ровно то,
            от чего разрезание и избавляло. Подписи ?v= проставляет
            services/frontend/tools/subset_pt_sans.py. */}
        <link
          rel="preload"
          as="font"
          type="font/woff2"
          href="/static/fonts/PTSansCaption-Regular-cyrillic.woff2?v=896019de"
          crossOrigin="anonymous"
        />
        <link
          rel="preload"
          as="font"
          type="font/woff2"
          href="/static/fonts/PTSansCaption-Bold-cyrillic.woff2?v=9febe527"
          crossOrigin="anonymous"
        />
      </head>
      <body>
        {/* Первым в теле: класс `pwa-standalone` нужен до первой отрисовки —
            от него зависит нижняя безопасная зона, а значит и место нижней
            панели кабинета. Обе половины сайта живут под этим layout, поэтому
            вопрос «мы в установленном приложении» задан здесь один раз. */}
        <StandaloneFlag />
        <InstallPromptCapture />
        {children}
      </body>
    </html>
  );
}
