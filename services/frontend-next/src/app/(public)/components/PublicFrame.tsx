import Link from "next/link";
import { Fragment, type CSSProperties, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import { assetQuery } from "@/lib/env";

import { HomeFooter } from "./HomeFooter";
import { HomeHeader } from "./HomeHeader";
import "../home.css";
import "./public-prose.css";

/**
 * Рамка публичной страницы с данными: статьи и товара.
 *
 * Шапка и подвал главной, путь по сайту и акцент публичной половины. Одна на
 * оба раздела: вторая копия разошлась бы в шапке, крошках или цвете первой же
 * правкой.
 *
 * **Обёртка `.home-wrap` стоит отдельно у шапки и у подвала, со
 * `display: contents`.** Правило `.home-wrap a` из home.css лежит вне слоёв CSS
 * и перебило бы любую утилиту на любой ссылке страницы, а блоки статьи рисует
 * рендер, общий с редактором. `contents` не рождает коробки, поэтому липкая
 * шапка липнет ко всей странице, а не к своей обёртке.
 *
 * **Акцент — токен, а не число.** Рендер блоков статьи и галерея товара красят
 * акцент через `--color-primary`, в кабинете это синий. Здесь токен
 * переопределяется зелёным на всё дерево страницы.
 *
 * Путь по сайту — названия, а не ссылки, кроме главной и разделов, у которых
 * страница есть (`{ name, href }`: «Калькуляторы», «Каталог» и его категории).
 * У статей страницы раздела пока нет, и ссылка вела бы в 404.
 */

const PUBLIC_ACCENT = {
  "--color-primary": "#1d7a4f",
  "--color-primary-dark": "#155e3c",
} as CSSProperties;

/** Пункт пути: название, или название со ссылкой, когда у раздела есть страница. */
export type TrailItem = string | { name: string; href: string };

export function PublicFrame({ trail, children }: { trail: TrailItem[]; children: ReactNode }) {
  const version = assetQuery();
  return (
    <div className="min-h-svh bg-background-light text-neutral-text" style={PUBLIC_ACCENT}>
      <div className="home-wrap contents">
        <HomeHeader version={version} />
      </div>

      <main className="mx-auto w-full max-w-[1180px] px-5 pb-16 pt-5 md:px-8 md:pt-6">
        <nav
          aria-label="Путь по сайту"
          className="mb-6 flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-1 text-[13px] font-bold text-neutral-text-secondary md:mb-8"
        >
          <Link
            href="/"
            className="shrink-0 transition-colors duration-fast ease-out hover:text-primary"
          >
            Главная
          </Link>
          {trail.map((item, index) => {
            const name = typeof item === "string" ? item : item.name;
            const className =
              index === trail.length - 1
                ? "min-w-0 max-w-full truncate text-neutral-text"
                : // Путь переносится на вторую строку, а не держится в одной:
                  // несжимаемые звенья по 40% ширины выталкивали страницу за
                  // край телефона (375px: +16px горизонтальной прокрутки на
                  // каждом товаре), а сжатые превращались в «К… › М…».
                  "max-w-full truncate";
            return (
              <Fragment key={`${index}:${name}`}>
                <Icon name="chevron_right" className="shrink-0 text-base text-[#9aa4b0]" />
                {typeof item === "string" ? (
                  <span className={className}>{name}</span>
                ) : (
                  <Link
                    href={item.href}
                    className={`${className} transition-colors duration-fast ease-out hover:text-primary`}
                  >
                    {name}
                  </Link>
                )}
              </Fragment>
            );
          })}
        </nav>

        {children}
      </main>

      <div className="home-wrap contents">
        <HomeFooter version={version} />
      </div>
    </div>
  );
}
