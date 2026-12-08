import type { Metadata } from "next";
import { Fragment } from "react";

import { CoverImage } from "@/components/articles/CoverImage";
import { Icon, type IconName } from "@/components/icons";
import { JsonLd } from "@/components/JsonLd";
import { APP_FEATURES, appFeature } from "@/content/app-features";
import { featurePagePath } from "@/content/feature-pages";
import { CALCULATOR_PAGES } from "@/content/calculators";
import { HOME_FAQ } from "@/content/home-faq";
import { OPENAPI_PATH, apiPath, examplePath, pagePath } from "@/lib/calculator-agent";
import { assetQuery } from "@/lib/env";
import { getHomeStats } from "@/lib/home-stats";
import { loadLatestArticles, type ArticleCard } from "@/lib/public-articles";
import { SITE, organization } from "@/lib/schema";
import { OG_BANNER, publicMetadata } from "@/lib/seo";

import { HomeFooter } from "./components/HomeFooter";
import { HomeHeader } from "./components/HomeHeader";
import { HomeProof } from "./components/HomeProof";
import { PhoneSlider } from "./components/PhoneSlider";
import { Shot, ShotFallbackScript } from "./components/Shot";
import "./home.css";

/* Скриншоты импортируются модулями, а не адресуются строкой в /static/.
   Только так до них дотягивается оптимизатор Next: он знает исходные размеры,
   отдаёт вариант под ширину слота и вшивает хэш содержимого в имя файла. Копии
   в томе frontend-static остались на месте намеренно — на них ещё ссылается
   templates/home.html старой половины, то есть путь отката из CLAUDE.md.
   Кириллическая «с» в именах *-сompany.webp по дороге исправлена на латинскую:
   в томе они так и лежат, и любой поиск по «company» их не находил. */
import catalogShot from "@/images/home/01-catalog.webp";
import aiDesignShot from "@/images/home/02-ai-design.webp";
import photoSearchShot from "@/images/home/03-photo-search.webp";
import ideasShot from "@/images/home/04-ideas.webp";
import portfolioShot from "@/images/home/05-portfolio.webp";
import mainShot from "@/images/home/06-main.webp";

/* Ширина слота телефона в hero — `.home-phone { max-width: 232px }`. На узком
   экране два мокапа делят строку пополам, отсюда первая ветка. Без `sizes`
   браузер считал бы картинку во всю ширину вьюпорта и брал самый крупный
   вариант из srcset — то есть ровно то, от чего мы уходим. */
const HERO_SIZES = "(max-width: 560px) 45vw, 232px";

/**
 * Главная — порт services/frontend/templates/home.html.
 *
 * Страница пересобирается раз в час, а не на каждый запрос: меняются на ней
 * только счётчики «Уже в Благоустрое» и блок «Журнал», и оба приходят из
 * Typesense. Посетитель всегда получает готовый HTML из кэша, а в сеть ходит
 * фоновая перерисовка — та же схема, что фоновая задача refresh_forever в
 * FastAPI.
 *
 * Час, а не сутки, — из-за сборки. `next build` пререндерит главную там, где
 * api-server нет, и она выходит без счётчиков и без статей. При сутках такая
 * версия жила до следующего дня, а с ежедневными деплоями — почти всегда:
 * 2026-11-30 прод отдавал из кэша именно её (`x-nextjs-prerender: 1`). Фоновая
 * перерисовка раз в час на TTFB по-прежнему не влияет.
 *
 * Сама страница серверная; в браузере живут только те куски, где есть
 * состояние: шапка с бургером, две карусели и блок «Уже в Благоустрое».
 */
export const revalidate = 3600;

export const metadata: Metadata = {
  ...publicMetadata({
    path: "/",
    // «ремонт» и «дизайн интерьера» в заголовке — не для красоты: по голому
    // «благоустрой» Яндекс показывает госпроект «Благоустрой!» и городское
    // благоустройство, а мы на 8-м месте (Вебмастер, 2026-11-30). В Google по
    // «благоустрой» — 4-я позиция и CTR 0,3 % (Search Console, ноябрь).
    // «Экосистема», а не «маркетплейс» и не «приложение»: сайт — не только
    // приложение, а магазином мы себя не называем (решение 2026-12-02).
    title: "Благоустрой — экосистема для ремонта и дизайна интерьера",
    description:
      // Держим в пределах ~155 символов: длиннее Google обрезает в выдаче.
      "Приложение «Благоустрой»: товары магазинов вашего города, ИИ-дизайн по фото, план ремонта, 12 калькуляторов материалов, мастера с портфолио. Бесплатно.",
    ogDescription:
      "Каталог товаров, идеи интерьеров, портфолио экспертов и мастеров в одном приложении.",
    image: {
      ...OG_BANNER,
      alt: "Благоустрой — всё для благоустройства дома в одном приложении. Каталог товаров, ИИ-дизайн интерьера, мастера с портфолио.",
    },
  }),
  robots: {
    index: true,
    follow: true,
    "max-image-preview": "large",
    "max-snippet": -1,
  },
  verification: {
    // Подтверждение прав на сайт в Google Search Console: тег должен остаться
    // на главной, иначе верификация слетит.
    google: "W44pd0ANWsSDkqHAg_nkib76y4246KwtjgpZbPMCo2o",
  },
};

const APP_SCREENSHOTS = [
  "06-main",
  "01-catalog",
  "02-ai-design",
  "03-photo-search",
  "04-ideas",
  "05-portfolio",
];

/* Тексты карточек живут в `content/app-features.ts`, здесь только порядок и
   цвет. Тот же модуль собирает featureList ниже, «О проекте» и llms.txt:
   пять копий одного списка уже разошлись однажды и с приложением, и между
   собой. Каждая функция модуля стоит на главной ровно в одной сетке. */
type Tone = { color: string; background: string };

const GREEN: Tone = { color: "#1d7a4f", background: "rgba(29,122,79,0.1)" };
const BLUE: Tone = { color: "#1e3a8a", background: "rgba(30,58,138,0.1)" };
const ORANGE: Tone = { color: "#c2410c", background: "rgba(194,65,12,0.1)" };
const NAVY: Tone = { color: "#2c3e77", background: "rgba(44,62,119,0.1)" };
const GOLD: Tone = { color: "#a5813a", background: "rgba(165,129,58,0.12)" };

const CLIENT_FEATURES: Array<[id: string, tone: Tone]> = [
  ["photo-search", GREEN],
  ["smart-search", NAVY],
  ["ai-design", BLUE],
  ["try-on", GREEN],
  ["catalog", ORANGE],
  ["experts", NAVY],
];

const RENOVATION_FEATURES: Array<[id: string, tone: Tone]> = [
  ["renovation-plan", GREEN],
  ["calculators", BLUE],
  ["estimate", GOLD],
  ["ideas", ORANGE],
  ["promo-blago", GREEN],
  ["club-card", NAVY],
];

const BUSINESS_CARDS: Array<{
  id: string;
  icon: IconName;
  title: string;
  text: string;
  tone: Tone;
}> = [
  {
    id: "companies",
    icon: "storefront",
    title: "Компаниям",
    text: "Каталог товаров с выгрузкой из учётной системы, выдача по городам, аналитика показов и заказы.",
    tone: { color: "#a16207", background: "rgba(161,98,7,0.1)" },
  },
  {
    id: "experts",
    icon: "photo_library",
    title: "Экспертам",
    text: "Портфолио проектов в «Идеях» и «Экспертах» с отмеченными товарами из каталога.",
    tone: BLUE,
  },
  {
    id: "masters",
    icon: "construction",
    title: "Мастерам",
    text: "Портфолио выполненных работ, специализации, города и прямые звонки от клиентов.",
    tone: BLUE,
  },
];

// Порядок слайдера: карточка с `first` открывает показ, то есть «Каталог»
// оказывается в центре на широком экране, а соседние — по краям.
const PHONE_SLIDES = [
  { src: photoSearchShot, alt: "Фотопоиск по каталогу в приложении «Благоустрой»", shot: "Скриншот: фотопоиск", caption: "Фотопоиск по каталогу" },
  { src: aiDesignShot, alt: "Экран ИИ-дизайна до и после", shot: "Скриншот: ИИ‑дизайн", caption: "ИИ‑дизайн: до и после" },
  { src: catalogShot, alt: "Каталог и корзина в приложении «Благоустрой»", shot: "Скриншот: каталог и корзина", caption: "Каталог", first: true },
  { src: portfolioShot, alt: "Портфолио мастера в приложении «Благоустрой»", shot: "Скриншот: портфолио мастера", caption: "Портфолио мастера" },
];

export default async function HomePage() {
  const v = assetQuery();
  const [stats, articles] = await Promise.all([getHomeStats(), loadLatestArticles(4)]);

  return (
    <div className="home-wrap">
      {/* Ручного <link rel="preload"> здесь больше нет: его ставит сам
          next/image по пропу `priority` — и ставит правильнее, чем можно
          вручную. Ручная ссылка вела на неоптимизированный оригинал в
          /static/, то есть после перехода на срезанные варианты она грузила
          бы третий, никому не нужный файл в 190 КБ; у next/image в preload
          уезжает тот же imagesrcset, что и в самой картинке. */}
      <ShotFallbackScript />
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@graph": [
            organization({
              description:
                "Платформа для благоустройства дома: каталог товаров от компаний вашего города, ИИ-инструменты для дизайна интерьера и специалисты с портфолио реальных работ — в мобильном приложении и в вебе.",
              // ОГРНИП отдельным identifier: свойства под него в schema.org нет,
              // а для Яндекса это подтверждение реального юрлица.
              identifier: {
                "@type": "PropertyValue",
                propertyID: "ОГРНИП",
                value: "321619600130782",
              },
              contactPoint: {
                "@type": "ContactPoint",
                contactType: "customer support",
                email: "erablaga@mail.ru",
                availableLanguage: "ru",
              },
            }),
            {
              "@type": "WebSite",
              "@id": `${SITE}/#website`,
              name: "Благоустрой",
              url: `${SITE}/`,
              inLanguage: "ru-RU",
              publisher: { "@id": `${SITE}/#organization` },
            },
            {
              "@type": "MobileApplication",
              "@id": `${SITE}/#app`,
              name: "Благоустрой",
              applicationCategory: "LifestyleApplication",
              operatingSystem: "iOS, Android",
              url: `${SITE}/`,
              // Не /get/ios и /get/android: это редиректы для клик-трекинга, и
              // они закрыты в robots.txt. Робот по ним не пойдёт. /download
              // открыт, и там обе кнопки.
              installUrl: `${SITE}/download`,
              downloadUrl: `${SITE}/download`,
              inLanguage: "ru-RU",
              publisher: { "@id": `${SITE}/#organization` },
              screenshot: APP_SCREENSHOTS.map(
                (name) => `${SITE}/static/img/index/${name}.webp`,
              ),
              offers: {
                "@type": "Offer",
                price: "0",
                priceCurrency: "RUB",
                // Голый price: "0" читается как «всё бесплатно» — уточняем, что
                // платными остаются генерации и сами товары.
                description:
                  "Скачивание и базовое использование бесплатны. Отдельно оплачивается каждая генерация ИИ-дизайна интерьера (50 ₽) и сами товары или работы — напрямую компании или специалисту.",
              },
              // Все функции приложения, а не пять самых старых: по этому списку
              // поисковики и ИИ-ассистенты судят, что приложение умеет.
              featureList: APP_FEATURES.map((feature) => `${feature.title}: ${feature.card}`),
            },
          ],
        }}
      />

      {/* ═══ Шапка ═══ */}
      <HomeHeader version={v} current="/" />

      <main id="home-main">
        {/* ═══ Hero ═══ */}
        <section id="top" className="home-hero">
          <div className="home-hero-col">
            <div className="home-badge">
              <Icon name="mobile" />
              Приложение для дизайна и ремонта
            </div>
            <h1 className="home-hero-title">
              Всё для благоустройства дома <span>в одном приложении</span>
            </h1>
            <p className="home-hero-lead">
              Каталог товаров от компаний вашего города, ИИ‑дизайн интерьера, план ремонта с
              калькуляторами и сметой, мастера с портфолио реальных работ.
            </p>
            <div className="home-hero-ctas">
              <a
                href="/get?utm_source=site&utm_medium=web&utm_campaign=app_install&utm_content=home_hero"
                className="home-hero-btn-primary"
              >
                <Icon name="download" />
                Скачать приложение
              </a>
              <a href="#clients" className="home-hero-btn-ghost">
                Как это работает
                <Icon name="arrow_downward" />
              </a>
            </div>
            <div className="home-hero-note">
              <Icon name="info" />
              Бесплатно — в App Store и Google Play
            </div>
          </div>

          <div className="home-hero-visual">
            <div className="home-phone home-phone-a">
              <div className="home-phone-screen">
                <Shot
                  src={mainShot}
                  alt="Главный экран приложения «Благоустрой»"
                  caption="Скриншот: главный экран приложения"
                  sizes={HERO_SIZES}
                  priority
                />
              </div>
            </div>
            <div className="home-phone home-phone-b">
              <div className="home-phone-screen">
                <Shot
                  src={ideasShot}
                  alt="Экран «Идеи» в приложении «Благоустрой»"
                  caption="Скриншот: экран «Идеи»"
                  sizes={HERO_SIZES}
                />
              </div>
            </div>
          </div>
        </section>

        {/* Цифры отрисованы прямо в HTML, чтобы краулеры и языковые модели их
            видели; браузер потом уточняет значения и дорисовывает ленту
            аватарок. Если счётчиков нет — секция скрыта до ответа Typesense, а
            в HTML нет ни одной цифры. */}
        <HomeProof initial={stats} />

        {/* ═══ Клиентам ═══ */}
        <section id="clients" className="home-section home-section--white">
          <div className="home-inner">
            <div className="home-clients-head">
              <div className="home-kicker" style={{ color: "#1d7a4f" }}>
                Клиентам
              </div>
              <h2 className="home-h2">Найдите, примерьте и закажите, не выходя из дома</h2>
              <p className="home-sub">
                Ищите товары и идеи, меняйте интерьер с помощью ИИ и связывайтесь с экспертами и
                мастерами напрямую.
              </p>
            </div>

            <FeatureGrid items={CLIENT_FEATURES} />

            <PhoneSlider slides={PHONE_SLIDES} />
          </div>
        </section>

        {/* ═══ Ремонт: план, расчёты, смета ═══
            Функции, которых до 2026-11-30 на сайте не было вовсе, хотя они
            есть в приложении у всех: план-журнал, калькуляторы, смета. */}
        <section id="renovation" className="home-section">
          <div className="home-inner">
            <div className="home-clients-head">
              <div className="home-kicker" style={{ color: "#1e3a8a" }}>
                Ремонт
              </div>
              <h2 className="home-h2">Ремонт по плану, а не наугад</h2>
              <p className="home-sub">
                Пошаговый план, точный расчёт материалов и смета по всем комнатам. Всё в телефоне
                и всё связано с каталогом.
              </p>
            </div>

            <FeatureGrid items={RENOVATION_FEATURES} />

            {/* Четыре калькулятора есть и на сайте: ссылки обычные, в серверном
                HTML, чтобы и краулер дошёл до страниц калькуляторов. */}
            <p className="home-sub home-sub--sm" style={{ marginTop: 28 }}>
              Посчитать онлайн, без установки:{" "}
              {CALCULATOR_PAGES.map((page, index) => (
                <Fragment key={page.kind}>
                  {index > 0 ? ", " : ""}
                  <a href={`/calculators/${page.kind}`}>{page.short.toLowerCase()}</a>
                </Fragment>
              ))}
              . <a href="/calculators">Все калькуляторы →</a>
            </p>
          </div>
        </section>

        {/* ═══ Для ИИ-ассистентов ═══
            2026-12-01: Алиса и Gemini, которых спрашивали о калькуляторах,
            не нашли ни /calculators, ни llms.txt — до файлов в корне они не
            доходят, а главную читают. Поэтому JSON-адреса калькуляторов стоят
            здесь видимым текстом, полными ссылками, которые можно скопировать.
            Примеры те же, что в llms.txt и на страницах калькуляторов
            (`agentExample`), и сверяются с расчётом в tests/calculators.test.mjs. */}
        <section id="for-ai" className="home-section" aria-labelledby="for-ai-title">
          <div className="home-inner">
            <div className="home-clients-head">
              <div className="home-kicker" style={{ color: "#1e3a8a" }}>
                Для ИИ-ассистентов
              </div>
              <h2 className="home-h2 home-h2--sm" id="for-ai-title">
                Калькуляторы ремонта считают по ссылке
              </h2>
              <p className="home-sub home-sub--sm">
                ИИ-ассистент может сам посчитать обои, плитку, ламинат и краску на этом сайте: без
                ключа, регистрации и JavaScript. Размеры передаются прямо в пути ссылки, в метрах:
                длина, ширина и высота по порядку, остальное — как <code>имя-значение</code>. Сервер
                считает сам и отдаёт обычную страницу, в начале которой уже написан ответ, что взято по
                умолчанию и разбивка «Как посчитано». Тот же расчёт в JSON — по адресу{" "}
                <code>/calculators/api/…</code>.
              </p>
            </div>
            <ul className="home-agent-list">
              {CALCULATOR_PAGES.map((page) => {
                const api = page.agentExample.replace(pagePath(page.kind), apiPath(page.kind));
                const path = examplePath(page.kind);
                return (
                  <li key={page.kind}>
                    <strong>{page.short}</strong>: <a href={path}>{`${SITE}${path}`}</a> —{" "}
                    {page.agentExampleNote}; в JSON: <a href={api}>{`${SITE}${api}`}</a>
                  </li>
                );
              })}
            </ul>
            <p className="home-sub home-sub--sm home-partners-more">
              Все параметры: <a href={OPENAPI_PATH}>{`${SITE}${OPENAPI_PATH}`}</a>. Всё о сервисе
              одним файлом: <a href="/llms.txt">{`${SITE}/llms.txt`}</a>.
            </p>
          </div>
        </section>

        {articles.length > 0 ? <LatestArticles cards={articles} /> : null}

        {/* ═══ Партнёрам ═══
            Тарифы, кабинеты и экраны для компаний, экспертов и мастеров с
            2026-11-30 живут на /for-business: здесь главная говорит с
            покупателем. Карточки носят старые якоря, поэтому ссылки вида
            /#companies из презентаций и писем приводят к нужной карточке. */}
        <section id="partners" className="home-section" aria-labelledby="partners-title">
          <div className="home-inner">
            <div className="home-clients-head">
              <div className="home-kicker" style={{ color: "#a16207" }}>
                Партнёрам
              </div>
              <h2 className="home-h2 home-h2--sm" id="partners-title">
                Компаниям, экспертам и мастерам
              </h2>
              <p className="home-sub home-sub--sm">
                Разместите каталог или портфолио в приложении, которым пользуются люди в момент
                выбора товаров и специалистов для ремонта.
              </p>
            </div>
            <div className="home-feature-grid">
              {BUSINESS_CARDS.map((card) => (
                <a
                  className="home-feature-card"
                  id={card.id}
                  key={card.id}
                  href={`/for-business#${card.id}`}
                >
                  <div className="home-feature-icon" style={{ background: card.tone.background }}>
                    <Icon name={card.icon} style={{ color: card.tone.color }} />
                  </div>
                  <h3 className="home-feature-title">{card.title}</h3>
                  <p className="home-feature-desc">{card.text}</p>
                </a>
              ))}
            </div>
            <p className="home-sub home-sub--sm home-partners-more">
              <a href="/for-business">Условия и возможности для бизнеса →</a>
            </p>
          </div>
        </section>

        {/* ═══ Частые вопросы ═══ */}
        <section id="faq" className="home-section" aria-labelledby="faq-title">
          <div className="home-inner">
            <div className="home-faq-head">
              <div className="home-kicker" style={{ color: "#1d7a4f" }}>
                Частые вопросы
              </div>
              <h2 className="home-h2 home-h2--sm" id="faq-title">
                Коротко о «Благоустрое»
              </h2>
            </div>
            <div className="home-faq-list">
              {HOME_FAQ.map((item, index) => (
                <details className="home-faq-item" key={item.q} open={index === 0}>
                  <summary>
                    {item.q}
                    <Icon name="keyboard_arrow_down" />
                  </summary>
                  <p className="home-faq-answer">{item.a}</p>
                </details>
              ))}
            </div>
          </div>
        </section>

        <JsonLd
          data={{
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "@id": `${SITE}/#faq`,
            isPartOf: { "@id": `${SITE}/#website` },
            mainEntity: HOME_FAQ.map((item) => ({
              "@type": "Question",
              name: item.q,
              acceptedAnswer: { "@type": "Answer", text: item.a },
            })),
          }}
        />

        {/* ═══ Финальный CTA ═══ */}
        <section className="home-final">
          <div className="home-final-box">
            <div className="home-final-text">
              <h2 className="home-final-title">Начните благоустройство сегодня</h2>
              <p className="home-final-sub">
                Скачайте приложение, чтобы находить компании, экспертов и мастеров своего города.
                Хотите рассказать о себе? Свяжитесь с нами, получите ссылку-приглашение и заполните
                профиль на сайте.
              </p>
            </div>
            <div className="home-final-actions">
              <a
                href="/get?utm_source=site&utm_medium=web&utm_campaign=app_install&utm_content=home_final"
                className="home-final-btn"
              >
                <Icon name="download" />
                Скачать приложение
              </a>
              <a href="/contact" className="home-final-register">
                <Icon name="mail" />
                Связаться с нами
              </a>
            </div>
          </div>
        </section>
      </main>

      {/* ═══ Футер ═══ */}
      <HomeFooter version={v} />
    </div>
  );
}

/** Карточка функции ведёт на её страницу (`/features/<slug>`), если она есть. */
function FeatureGrid({ items }: { items: Array<[id: string, tone: Tone]> }) {
  return (
    <div className="home-feature-grid">
      {items.map(([id, tone]) => {
        const feature = appFeature(id);
        const href = featurePagePath(id);
        const body = (
          <>
            <div className="home-feature-icon" style={{ background: tone.background }}>
              <Icon name={feature.icon} style={{ color: tone.color }} />
            </div>
            <h3 className="home-feature-title">{feature.title}</h3>
            <p className="home-feature-desc">{feature.card}</p>
          </>
        );
        return href ? (
          <a className="home-feature-card" href={href} key={id}>
            {body}
          </a>
        ) : (
          <div className="home-feature-card" key={id}>
            {body}
          </div>
        );
      })}
    </div>
  );
}

/**
 * Свежие статьи журнала. Это единственная ссылка на статьи с главной: без неё
 * поисковик находил их только в карте сайта, а вес главной до них не доходил.
 * Списка всех статей (`/articles`) пока нет, поэтому ссылки ведут на сами
 * статьи.
 */
function LatestArticles({ cards }: { cards: ArticleCard[] }) {
  return (
    <section id="journal" className="home-section home-section--white" aria-labelledby="journal-title">
      <div className="home-inner">
        <div className="home-clients-head">
          <div className="home-kicker" style={{ color: "#c2410c" }}>
            Журнал
          </div>
          <h2 className="home-h2 home-h2--sm" id="journal-title">
            Статьи о ремонте и дизайне
          </h2>
          <p className="home-sub home-sub--sm">
            Реальные проекты, материалы и решения. В приложении статью можно скачать и читать без
            интернета.
          </p>
        </div>
        <ul className="home-articles">
          {cards.map((card) => (
            <li key={card.id}>
              <a href={card.path} className="home-article">
                <span className="home-article-cover">
                  {card.coverUrl ? <CoverImage src={card.coverUrl} loading="lazy" /> : null}
                </span>
                <span className="home-article-body">
                  <span className="home-article-title">{card.title}</span>
                  {card.readingMinutes > 0 ? (
                    <span className="home-article-meta">{card.readingMinutes} мин чтения</span>
                  ) : null}
                </span>
              </a>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
