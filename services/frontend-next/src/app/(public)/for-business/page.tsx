import type { Metadata } from "next";

import { Icon, type IconName } from "@/components/icons";
import { JsonLd } from "@/components/JsonLd";
import { assetQuery } from "@/lib/env";
import { SITE, breadcrumbs } from "@/lib/schema";
import { OG_BANNER, publicMetadata } from "@/lib/seo";

import { BrowserSlider } from "../components/BrowserSlider";
import { HomeFooter } from "../components/HomeFooter";
import { HomeHeader } from "../components/HomeHeader";
import { Shot, ShotFallbackScript } from "../components/Shot";
import "../home.css";

import company1 from "@/images/home/01-company.webp";
import expert1 from "@/images/home/01-expert.webp";
import master1 from "@/images/home/01-master.webp";
import allProductsShot from "@/images/home/all_products.webp";
import company2 from "@/images/home/02-company.webp";
import expert2 from "@/images/home/02-expert.webp";
import master2 from "@/images/home/02-master.webp";
import company3 from "@/images/home/03-company.webp";
import expert3 from "@/images/home/03-expert.webp";
import master3 from "@/images/home/03-master.webp";
import company4 from "@/images/home/04-company.webp";
import company5 from "@/images/home/05-company.webp";

/* Окно браузера — `.home-browser-wrap { max-width: 880px }`, до этой ширины
   оно тянется во всю колонку. */
const BROWSER_SIZES = "(max-width: 920px) 100vw, 880px";

/**
 * «Для бизнеса» — компаниям, экспертам и мастерам.
 *
 * До 2026-11-30 эти блоки стояли на главной между рассказом о бесплатном
 * приложении и FAQ: покупателя сбивали тарифы и кабинеты, а компания не
 * получала отдельной страницы, на которую можно сослаться. Разметка блоков
 * перенесена без изменений; якоря `#companies`, `#experts`, `#masters` те же,
 * и пункты меню ведут сюда (`HomeHeader`). Старые ссылки `/#companies` с
 * главной попадают в блок «Партнёрам», откуда одна ссылка ведёт сюда.
 *
 * Страница статическая: ничего живого на ней нет. Спецпакет прячется по дате
 * при сборке, как и раньше на главной.
 */
export const revalidate = 3600;

export const metadata: Metadata = {
  ...publicMetadata({
    path: "/for-business",
    title: "«Благоустрой» для компаний, дизайнеров и мастеров",
    description:
      "Разместите каталог товаров, портфолио проектов или работ в приложении «Благоустрой»: выдача по городам, товары из каталога в проектах, аналитика, прямые звонки.",
    ogDescription:
      "Каталог компании, портфолио экспертов и мастеров, товары из каталога в проектах.",
    image: OG_BANNER,
  }),
  robots: {
    index: true,
    follow: true,
    "max-image-preview": "large",
    "max-snippet": -1,
  },
};

export default function ForBusinessPage() {
  const v = assetQuery();

  return (
    <div className="home-wrap">
      <ShotFallbackScript />
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@type": "WebPage",
          "@id": `${SITE}/for-business#page`,
          url: `${SITE}/for-business`,
          name: "«Благоустрой» для компаний, дизайнеров и мастеров",
          inLanguage: "ru-RU",
          isPartOf: { "@id": `${SITE}/#website` },
          about: { "@id": `${SITE}/#app` },
          publisher: { "@id": `${SITE}/#organization` },
        }}
      />
      {/* Хлебные крошки — отдельным документом, как на остальных страницах. */}
      <JsonLd data={breadcrumbs([["Для бизнеса", "/for-business"]])} />

      <HomeHeader version={v} current="/for-business" />

      <main id="home-main">
        <section id="top" className="home-section home-section--white">
          <div className="home-inner">
            <div className="home-clients-head">
              <div className="home-kicker" style={{ color: "#a16207" }}>
                Для бизнеса
              </div>
              <h1 className="home-h2">Компаниям, экспертам и мастерам</h1>
              <p className="home-sub">
                «Благоустрой» — приложение, которым пользуются люди в момент выбора товаров,
                дизайнера и мастера для ремонта. Компании размещают каталог, эксперты и мастера —
                портфолио; всем этим управляют из кабинета на сайте.
              </p>
            </div>
          </div>
        </section>

        {/* ═══ Компаниям ═══ */}
        <section id="companies" className="home-section">
          <div className="home-inner home-split home-split--text-left">
            <div className="home-split-text">
              <div className="home-kicker" style={{ color: "#a16207" }}>
                Компаниям
              </div>
              <h2 className="home-h2 home-h2--sm">
                Покажите товары людям, которые планируют ремонт
              </h2>
              <p className="home-sub home-sub--sm">
                Разместите каталог в приложении, которым пользуются люди в момент выбора мебели,
                материалов и техники для дома.
              </p>
              <ul className="home-list">
                <ListItem color="#a16207" icon="upload_file" title="Загрузка товаров вручную или автоматически.">
                  Подключите выгрузку из вашей учётной системы, чтобы обновлять каталог из одного
                  источника.
                </ListItem>
                <ListItem color="#a16207" icon="monitoring" title="Аналитика показов и кликов.">
                  Видите, какие товары смотрят, по каким переходят и что добавляют в корзину.
                </ListItem>
                <ListItem color="#a16207" icon="tune" title="Настройка показов.">
                  Управляйте тем, какие товары и в каких разделах видит покупатель.
                </ListItem>
                <ListItem color="#a16207" icon="location_city" title="Выдача по городам.">
                  Выберите города, в которых работаете, и показывайтесь пользователям в выбранных
                  городах.
                </ListItem>
              </ul>
            </div>
            <BrowserSlider
              label="Экраны кабинета компании"

              dotsLabel="Выбор экрана кабинета компании"
              url="erablaga.ru — кабинет компании"
              caption="Кабинет компании на сайте: каталог, импорт товаров, настройка профиля, заказы, аналитика"
              slides={[
                { src: company1, alt: "Экран кабинета компании 1" },
                { src: company2, alt: "Экран кабинета компании 2" },
                { src: company3, alt: "Экран кабинета компании 3" },
                { src: company4, alt: "Кабинет компании: заказы" },
                { src: company5, alt: "Кабинет компании: аналитика" },
              ]}
            />
          </div>
        </section>

        <section id="partners" className="home-partners" aria-labelledby="partners-title">
          <div className="home-inner">
            <div className="home-partners-card">
              <div className="home-partners-intro">
                <h2 id="partners-title" className="home-h2 home-h2--sm">
                  Как стать партнёром «Благоустроя»
                </h2>
                <p>Из презентации вы узнаете, как разместить каталог, работать с дизайнерами
                  и получать заявки от клиентов.</p>
                <div className="home-partners-actions">
                  <a
                    className="home-btn-download"
                    href="/blagoustroy-partners.pdf"
                    target="_blank"
                    rel="noopener"
                  >
                    Открыть презентацию · PDF
                  </a>
                  <a className="home-partners-contact" href="tel:+79282269408">Позвонить в отдел партнёров</a>
                </div>
              </div>
              {Date.now() < Date.parse("2026-12-11T00:00:00+03:00") && (
                <div className="home-partners-price">
                  <p className="home-kicker">Спецпакет для компаний</p>
                  <h3>49 000 ₽ <small>за 5 месяцев</small></h3>
                  <p>Один платёж без НДС. Три месяца размещения и ещё два в подарок.
                    Без ограничений по товарам и городам.</p>
                  <p><strong>9 800 ₽ в месяц · выгода 26 000 ₽</strong></p>
                  <p className="home-partners-terms">Зафиксируйте цену до <time dateTime="2026-12-10">10 декабря 2026</time>.
                    <br />
                    С 1 января 2027 тарифы начинаются от 15 000 ₽ в месяц за один город
                    и до 10 000 товаров.</p>
                </div>
              )}
            </div>
          </div>
        </section>

        {/* ═══ Экспертам ═══ */}
        <section id="experts" className="home-section home-section--white">
          <div className="home-inner home-split home-split--text-right">
            <BrowserSlider
              label="Экраны кабинета эксперта"

              dotsLabel="Выбор экрана кабинета эксперта"
              url="erablaga.ru — кабинет эксперта"
              caption="Кабинет эксперта на сайте: проекты, профиль, аналитика"
              slides={[
                { src: expert1, alt: "Кабинет эксперта: проекты" },
                { src: expert2, alt: "Кабинет эксперта: профиль" },
                { src: expert3, alt: "Кабинет эксперта: аналитика" },
              ]}
            />
            <div className="home-split-text">
              <div className="home-kicker" style={{ color: "#1e3a8a" }}>
                Экспертам
              </div>
              <h2 className="home-h2 home-h2--sm">
                Портфолио, которое помогает привлекать внимание клиентов
              </h2>
              <p className="home-sub home-sub--sm">
                Для дизайнеров, архитекторов, фитодизайнеров и других специалистов по интерьеру и
                пространству.
              </p>
              <ul className="home-list">
                <ListItem color="#1e3a8a" icon="photo_library" title="Публикуйте проекты.">
                  Ваши работы появляются в разделах «Идеи» и «Эксперты».
                </ListItem>
                <ListItem color="#1e3a8a" icon="link" title="Интерьеры с товарами из каталога.">
                  Отмечайте в проектах реальные товары компаний: клиент видит выбранные позиции и
                  может перейти к ним.
                </ListItem>
                <ListItem color="#1e3a8a" icon="location_city" title="Работа по городам.">
                  Настройте, в каких городах показывать ваш профиль и проекты.
                </ListItem>
                <ListItem color="#1e3a8a" icon="analytics" title="Аналитика по проектам.">
                  Просмотры, добавления в избранное, переходы к отмеченным товарам, звонки из
                  профиля и география интереса.
                </ListItem>
              </ul>
            </div>
          </div>
        </section>

        {/* ═══ Мастерам ═══ */}
        <section id="masters" className="home-section">
          <div className="home-inner home-split home-split--text-left">
            <div className="home-split-text">
              <div className="home-kicker" style={{ color: "#1e3a8a" }}>
                Мастерам
              </div>
              <h2 className="home-h2 home-h2--sm">Покажите клиентам свои выполненные работы</h2>
              <p className="home-sub home-sub--sm">
                Для сантехников, электриков, плиточников, маляров и других мастеров ремонта.
              </p>
              <ul className="home-list">
                <ListItem color="#1e3a8a" icon="photo_library" title="Портфолио выполненных работ.">
                  Публикуйте фотографии своих объектов: они говорят за вас лучше объявлений.
                </ListItem>
                <ListItem color="#1e3a8a" icon="construction" title="Специализации.">
                  Отметьте, какие работы умеете делать, и попадайте в поиск именно по ним.
                </ListItem>
                <ListItem color="#1e3a8a" icon="location_city" title="Города работы.">
                  Укажите города, в которых вы работаете, чтобы профиль показывался в
                  соответствующих разделах.
                </ListItem>
                <ListItem color="#1e3a8a" icon="sell" title="Товары из каталога.">
                  Отмечайте в работах использованные материалы и товары, чтобы клиент мог перейти к
                  выбранным позициям.
                </ListItem>
                <ListItem
                  color="#1e3a8a"
                  icon="call"
                  title="Возможность получать прямые звонки от клиентов."
                >
                  Без посредников.
                </ListItem>
              </ul>
            </div>
            <BrowserSlider
              label="Экраны кабинета мастера"

              dotsLabel="Выбор экрана кабинета мастера"
              url="erablaga.ru — кабинет мастера"
              caption="Кабинет мастера на сайте: проекты, профиль, аналитика"
              slides={[
                { src: master1, alt: "Кабинет мастера: проекты" },
                { src: master2, alt: "Кабинет мастера: профиль" },
                { src: master3, alt: "Кабинет мастера: аналитика" },
              ]}
            />
          </div>
        </section>

        {/* ═══ Товары из каталога в проектах ═══ */}
        <section id="catalog-in-projects" className="home-section home-section--white">
          <div className="home-inner home-catalog-band">
            <div className="home-kicker" style={{ color: "#1d7a4f" }}>
              Экспертам и мастерам
            </div>
            <h2 className="home-h2 home-h2--sm">Товары из каталога в ваших проектах</h2>
            <p className="home-sub home-sub--sm">
              Собирайте интерьеры и работы из реальных товаров компаний. Клиент видит, из чего
              сделан проект, и может перейти к отмеченным товарам.
            </p>
            <div className="home-browser-wrap">
              <div className="home-browser">
                <div className="home-browser-bar">
                  <span className="dot" />
                  <span className="dot" />
                  <span className="dot" />
                  <span className="home-browser-url">erablaga.ru — товары в проекте</span>
                </div>
                <div className="home-browser-body home-browser-body--all-products">
                  <Shot
                    src={allProductsShot}
                    alt="Все товары каталога для проекта"
                    caption="Скриншот: выбор товаров из каталога для проекта"
                    icon="image"
                    sizes={BROWSER_SIZES}
                  />
                </div>
              </div>
              <div className="home-browser-cap">
                Отмеченные товары в проекте: клиент видит их и может перейти к ним
              </div>
            </div>
          </div>
        </section>


        {/* ═══ Финальный CTA ═══ */}
        <section className="home-final">
          <div className="home-final-box">
            <div className="home-final-text">
              <h2 className="home-final-title">Расскажите о себе в «Благоустрое»</h2>
              <p className="home-final-sub">
                Свяжитесь с нами, получите ссылку-приглашение и заполните профиль на сайте.
                Покупатели увидят его в приложении своего города.
              </p>
            </div>
            <div className="home-final-actions">
              <a href="/contact" className="home-final-btn">
                <Icon name="mail" />
                Связаться с нами
              </a>
              <a href="/login" className="home-final-register">
                <Icon name="login" />
                Войти в кабинет
              </a>
            </div>
          </div>
        </section>
      </main>

      <HomeFooter version={v} />
    </div>
  );
}

function ListItem({
  color,
  icon,
  title,
  children,
}: {
  color: string;
  icon: IconName;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <li>
      <Icon name={icon} style={{ color }} />
      <span className="txt">
        <b>{title}</b> {children}
      </span>
    </li>
  );
}
