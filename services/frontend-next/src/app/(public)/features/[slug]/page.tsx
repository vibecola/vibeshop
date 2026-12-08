import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { Icon } from "@/components/icons";
import { JsonLd } from "@/components/JsonLd";
import { FEATURE_PAGES, FEATURES_CHECKED, featurePage, type FeaturePage } from "@/content/feature-pages";
import { getCoverage, getGenerationPriceRub } from "@/lib/coverage";
import { assetQuery } from "@/lib/env";
import { SITE, breadcrumbs } from "@/lib/schema";
import { OG_BANNER, publicMetadata } from "@/lib/seo";

import { HomeFooter } from "../../components/HomeFooter";
import { HomeHeader } from "../../components/HomeHeader";
import { Shot, ShotFallbackScript } from "../../components/Shot";
import "../../home.css";
import "../features.css";
import { FeatureFacts } from "../FeatureFacts";

import aiDesignShot from "@/images/home/02-ai-design.webp";
import photoSearchShot from "@/images/home/03-photo-search.webp";
import ideasShot from "@/images/home/04-ideas.webp";

/**
 * Страница одной функции приложения: `/features/<slug>`.
 *
 * Порядок блоков подчинён тому, как такую страницу читает ИИ-ассистент,
 * которого попросили посоветовать сервис для ремонта: прямой ответ в первом
 * абзаце (его цитируют целиком), «Коротко» — цена, города, масштаб, где
 * скачать, дата проверки; шаги; кому подойдёт и кому нет; что важно знать;
 * вопросы с `FAQPage`. Тексты — в `content/feature-pages.ts`.
 *
 * Блока «Что умеет приложение» из `app-features.ts` здесь нет (2026-11-30):
 * на страницах он повторял шаги и ограничения почти дословно, а повтор
 * ассистент читает как воду. Подробности функций остаются в `llms-full.txt`.
 *
 * Города, счётчики и цена генерации живые, поэтому страница пересобирается
 * раз в час, как главная. Неизвестный slug — 404 (`dynamicParams = false`),
 * а не пустая страница в индексе.
 */
export const dynamicParams = false;
export const revalidate = 3600;

export function generateStaticParams() {
  return FEATURE_PAGES.map((page) => ({ slug: page.slug }));
}

type Params = { params: Promise<{ slug: string }> };

export async function generateMetadata({ params }: Params): Promise<Metadata> {
  const page = featurePage((await params).slug);
  if (!page) return {};
  return {
    ...publicMetadata({
      path: `/features/${page.slug}`,
      title: page.metaTitle,
      description: page.description,
      ogTitle: page.h1,
      image: OG_BANNER,
    }),
    robots: {
      index: true,
      follow: true,
      "max-image-preview": "large",
      "max-snippet": -1,
    },
  };
}

const SHOTS = {
  "ai-design": { src: aiDesignShot, alt: "ИИ-дизайн интерьера в приложении «Благоустрой»: до и после" },
  "photo-search": { src: photoSearchShot, alt: "Поиск товара по фото в приложении «Благоустрой»" },
  ideas: { src: ideasShot, alt: "Раздел «Идеи» в приложении «Благоустрой»" },
} as const;

/** Установка из страницы функции считается отдельно по `utm_content`. */
function installHref(page: FeaturePage, place: string) {
  return `/get?utm_source=site&utm_medium=web&utm_campaign=feature_page&utm_content=${page.slug}_${place}`;
}

export default async function FeaturePageView({ params }: Params) {
  const page = featurePage((await params).slug);
  if (!page) notFound();

  const v = assetQuery();
  const shot = page.shot ? SHOTS[page.shot] : null;
  const [coverage, price] = await Promise.all([getCoverage(), getGenerationPriceRub()]);
  // Строка с ценой генерации без самой цены хуже, чем никакой.
  const cost = page.cost.includes("{price}")
    ? price
      ? page.cost.replace("{price}", String(price))
      : null
    : page.cost;
  const related = page.related
    .map((slug) => featurePage(slug))
    .filter((item): item is FeaturePage => Boolean(item));
  const url = `${SITE}/features/${page.slug}`;

  return (
    <div className="home-wrap">
      <ShotFallbackScript />
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@type": "WebPage",
          "@id": `${url}#page`,
          url,
          name: page.h1,
          description: page.lead,
          inLanguage: "ru-RU",
          dateModified: FEATURES_CHECKED.date,
          isPartOf: { "@id": `${SITE}/#website` },
          about: { "@id": `${SITE}/#app` },
          publisher: { "@id": `${SITE}/#organization` },
        }}
      />
      <JsonLd
        data={breadcrumbs([
          ["Возможности", "/features"],
          [page.name, `/features/${page.slug}`],
        ])}
      />
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@type": "FAQPage",
          "@id": `${url}#faq`,
          isPartOf: { "@id": `${url}#page` },
          mainEntity: page.faq.map((item) => ({
            "@type": "Question",
            name: item.q,
            acceptedAnswer: { "@type": "Answer", text: item.a },
          })),
        }}
      />

      <HomeHeader version={v} current="/features" />

      <main id="home-main">
        <section id="top" className={`home-hero${shot ? "" : " feature-hero--text"}`}>
          <div className="home-hero-col">
            <nav className="feature-crumbs" aria-label="Путь по сайту">
              <a href="/">Главная</a>
              <Icon name="chevron_right" />
              <a href="/features">Возможности</a>
            </nav>
            <h1 className="home-hero-title feature-title">{page.h1}</h1>
            <p className="home-hero-lead feature-lead">{page.lead}</p>
            <div className="home-hero-ctas">
              <a href={installHref(page, "hero")} className="home-hero-btn-primary">
                <Icon name="download" />
                Скачать приложение
              </a>
              {page.web ? (
                <a href={page.web.href} className="home-hero-btn-ghost">
                  {page.web.label}
                  <Icon name="arrow_forward" />
                </a>
              ) : (
                <a href="#how" className="home-hero-btn-ghost">
                  Как это работает
                  <Icon name="arrow_downward" />
                </a>
              )}
            </div>
            <div className="home-hero-note">
              <Icon name="info" />
              Бесплатно в App Store и Google Play
            </div>
          </div>
          {shot ? (
            <div className="feature-hero-visual">
              <div className="home-phone">
                <div className="home-phone-screen">
                  <Shot
                    src={shot.src}
                    alt={shot.alt}
                    caption={shot.alt}
                    sizes="(max-width: 560px) 60vw, 232px"
                    priority
                  />
                </div>
              </div>
            </div>
          ) : null}
        </section>

        <div className="home-inner feature-facts-wrap">
          <FeatureFacts cost={cost} coverage={coverage} />
        </div>

        <section id="how" className="home-section home-section--white" aria-labelledby="how-title">
          <div className="home-inner">
            <div className="home-clients-head">
              <div className="home-kicker" style={{ color: "#1d7a4f" }}>
                Как это работает
              </div>
              <h2 className="home-h2 home-h2--sm" id="how-title">
                {page.steps.length} {stepsWord(page.steps.length)}
              </h2>
            </div>
            <ol className="feature-steps">
              {page.steps.map((step, index) => (
                <li key={step.title} className="home-feature-card">
                  <span className="feature-step-num" aria-hidden="true">
                    {index + 1}
                  </span>
                  <h3 className="home-feature-title">{step.title}</h3>
                  <p className="home-feature-desc">{step.text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="home-section" aria-labelledby="fit-title">
          <div className="home-inner feature-columns">
            <div>
              <div className="home-kicker" style={{ color: "#1d7a4f" }}>
                Кому подойдёт
              </div>
              <h2 className="home-h2 home-h2--sm" id="fit-title">
                Когда это пригодится
              </h2>
              <ul className="home-list feature-list">
                {page.fitFor.map((line) => (
                  <li key={line}>
                    <Icon name="check" style={{ color: "#1d7a4f" }} />
                    <span className="txt">{line}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div>
              <div className="home-kicker" style={{ color: "#c2410c" }}>
                Кому не подойдёт
              </div>
              <h2 className="home-h2 home-h2--sm">Когда лучше выбрать другое</h2>
              <ul className="home-list feature-list">
                {page.notFor.map((line) => (
                  <li key={line}>
                    <Icon name="close" style={{ color: "#c2410c" }} />
                    <span className="txt">{line}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </section>

        <section className="home-section home-section--white" aria-labelledby="notes-title">
          <div className="home-inner">
            <div className="home-kicker" style={{ color: "#a16207" }}>
              Ограничения и условия
            </div>
            <h2 className="home-h2 home-h2--sm" id="notes-title">
              Что важно знать
            </h2>
            <ul className="home-list feature-list">
              {page.notes.map((line) => (
                <li key={line}>
                  <Icon name="info" style={{ color: "#a16207" }} />
                  <span className="txt">{line}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section id="faq" className="home-section" aria-labelledby="faq-title">
          <div className="home-inner">
            <div className="home-faq-head">
              <div className="home-kicker" style={{ color: "#1d7a4f" }}>
                Частые вопросы
              </div>
              <h2 className="home-h2 home-h2--sm" id="faq-title">
                {page.name}: вопросы и ответы
              </h2>
            </div>
            <div className="home-faq-list">
              {page.faq.map((item, index) => (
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

        <section className="home-section home-section--white" aria-labelledby="more-title">
          <div className="home-inner">
            <div className="home-clients-head">
              <div className="home-kicker" style={{ color: "#c2410c" }}>
                Ещё в приложении
              </div>
              <h2 className="home-h2 home-h2--sm" id="more-title">
                Что ещё пригодится для ремонта
              </h2>
            </div>
            <div className="home-feature-grid">
              {related.map((item) => (
                <a className="home-feature-card" href={`/features/${item.slug}`} key={item.slug}>
                  <h3 className="home-feature-title">{item.name}</h3>
                  <p className="home-feature-desc">{item.description}</p>
                </a>
              ))}
            </div>
            <p className="home-sub home-sub--sm home-partners-more">
              <a href="/features">Все возможности приложения →</a>
            </p>
          </div>
        </section>

        <section className="home-final">
          <div className="home-final-box">
            <div className="home-final-text">
              <h2 className="home-final-title">Попробуйте в приложении</h2>
              <p className="home-final-sub">
                «Благоустрой» бесплатный, для iPhone и Android. Товары, эксперты и компании
                показываются для вашего города.
              </p>
            </div>
            <div className="home-final-actions">
              <a href={installHref(page, "final")} className="home-final-btn">
                <Icon name="download" />
                Скачать приложение
              </a>
            </div>
          </div>
        </section>
      </main>

      <HomeFooter version={v} />
    </div>
  );
}

function stepsWord(count: number) {
  if (count % 10 === 1 && count % 100 !== 11) return "шаг";
  if ([2, 3, 4].includes(count % 10) && ![12, 13, 14].includes(count % 100)) return "шага";
  return "шагов";
}
