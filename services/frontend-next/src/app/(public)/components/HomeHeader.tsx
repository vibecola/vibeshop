"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Icon } from "@/components/icons";

/**
 * Шапка главной с мобильным меню.
 *
 * Раньше меню открывал инлайновый скрипт: разметка была серверной, и без него
 * бургер не работал бы вовсе. Теперь состояние обычное, React-овское — а вместе
 * с ним появилось то, чего в скрипте не было даром: меню закрывается по Escape
 * и по переходу по ссылке одинаково, без ручного обхода узлов.
 */

/**
 * Разделы меню. «Клиентам» живёт на главной, остальные три — на
 * `/for-business` (2026-11-30): главная говорит с покупателем, а тарифы и
 * кабинеты, стоявшие на ней рядом с бесплатным приложением, сбивали с толку
 * обе аудитории и размывали её релевантность.
 */
const LINKS = [
  // Каталог первым (2026-12-02): это единственный вход в разделы товаров с
  // любой страницы, и для поиска тоже — до него на 26 тысяч товаров не вела
  // ни одна ссылка с сайта.
  { page: "/catalog", hash: "", text: "Каталог" },
  { page: "/features", hash: "", text: "Возможности" },
  { page: "/", hash: "#clients", text: "Клиентам" },
  { page: "/for-business", hash: "#companies", text: "Компаниям" },
  { page: "/for-business", hash: "#experts", text: "Экспертам" },
  { page: "/for-business", hash: "#masters", text: "Мастерам" },
] as const;

export type HeaderPage = "/" | "/for-business" | "/features" | null;

/**
 * `current` — на какой странице стоит шапка. Пункт своей страницы ведёт на якорь
 * (без перезагрузки), чужой — на страницу с якорем; логотип на главной ведёт
 * наверх, на остальных — на главную. Шапка одна, а не копия на страницу:
 * разошлись бы кнопки «Войти» и «Скачать».
 */
export function HomeHeader({
  version = "",
  current = null,
}: {
  version?: string;
  current?: HeaderPage;
}) {
  const [open, setOpen] = useState(false);
  // Пункт без якоря («Возможности») — всегда сама страница: пустой href
  // перезагрузил бы текущую.
  const hrefOf = (link: (typeof LINKS)[number]) =>
    link.page === current && link.hash ? link.hash : `${link.page}${link.hash}`;

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        document.getElementById("home-burger")?.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open]);

  return (
    <header className="home-header">
      <div className="home-header-inner">
        <a href={current === "/" ? "#top" : "/"} className="home-brand">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={`/static/logo.png${version}`}
            alt="Благоустрой"
            style={{ width: 42, height: 42, objectFit: "contain" }}
          />
          <span style={{ display: "flex", flexDirection: "column", lineHeight: 1 }}>
            <span className="home-brand-name">Благоустрой</span>
            <span className="home-brand-sub">дизайн &amp; ремонт</span>
          </span>
        </a>

        <nav className="home-nav">
          {LINKS.map((link) => (
            <a href={hrefOf(link)} key={link.text}>
              {link.text}
            </a>
          ))}
        </nav>

        <div className="home-header-actions">
          <a href="/login" className="home-btn-login" title="Войти в личный кабинет">
            <Icon name="login" />
            Войти
          </a>
          <a
            href="/get?utm_source=site&utm_medium=web&utm_campaign=app_install&utm_content=home_header"
            className="home-btn-download"
          >
            <Icon name="download" style={{ fontSize: 19 }} />
            Скачать
          </a>
          <button
            type="button"
            className="home-burger"
            id="home-burger"
            aria-label={open ? "Закрыть меню" : "Открыть меню"}
            aria-expanded={open ? "true" : "false"}
            aria-controls="home-mobile-menu"
            onClick={() => setOpen((value) => !value)}
          >
            <Icon name={open ? "close" : "menu"} style={{ fontSize: 24 }} />
          </button>
        </div>
      </div>

      <nav
        className={`home-mobile-menu${open ? " is-open" : ""}`}
        id="home-mobile-menu"
        aria-label="Мобильная навигация"
        onClick={(event) => {
          // Любая ссылка внутри — это переход по якорю; меню поверх контента,
          // к которому только что перешли, мешает.
          if ((event.target as HTMLElement).closest("a")) setOpen(false);
        }}
      >
        {LINKS.map((link) => (
          <a href={hrefOf(link)} key={link.text}>
            {link.text}
          </a>
        ))}
        {/* «О проекте» — страница этого же сервиса, поэтому Link: переход без
            перезагрузки. Остальные пункты меню — якоря на главной и на
            «Для бизнеса». */}
        <Link href="/about">О проекте</Link>
        <a href="/login" className="home-mobile-login">
          Войти
        </a>
      </nav>
    </header>
  );
}
