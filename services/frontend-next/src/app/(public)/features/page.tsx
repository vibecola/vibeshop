import type { Metadata } from "next";

import { Icon } from "@/components/icons";
import { JsonLd } from "@/components/JsonLd";
import { APP_FEATURE_GROUPS, APP_LIMITS } from "@/content/app-features";
import { FEATURE_PAGES, featurePagePath } from "@/content/feature-pages";
import { getCoverage, getGenerationPriceRub } from "@/lib/coverage";
import { assetQuery } from "@/lib/env";
import { SITE, breadcrumbs } from "@/lib/schema";
import { OG_BANNER, publicMetadata } from "@/lib/seo";

import { HomeFooter } from "../components/HomeFooter";
import { HomeHeader } from "../components/HomeHeader";
import "../home.css";
import "./features.css";
import { FeatureFacts } from "./FeatureFacts";

/**
 * «Возможности» — хаб страниц функций.
 *
 * Все функции приложения по группам из `content/app-features.ts`; у тех, что
 * раскрыты отдельной страницей, карточка ведёт на неё. Хаб нужен и людям, и
 * роботу: через него поисковик доходит до страниц функций, а ассистент видит
 * список целиком на одной странице. Города, счётчики и цена генерации живые
 * (`coverage.ts`), поэтому страница пересобирается раз в час.
 */
export const revalidate = 3600;

export const metadata: Metadata = {
  ...publicMetadata({
    path: "/features",
    title: "Возможности приложения «Благоустрой» для ремонта и дизайна",
    description:
      "ИИ-дизайн интерьера, поиск по фото, план ремонта по этапам, 12 калькуляторов материалов, смета, поиск обычными словами, идеи и мастера, промокод «БЛАГО».",
    image: OG_BANNER,
  }),
  robots: {
    index: true,
    follow: true,
    "max-image-preview": "large",
    "max-snippet": -1,
  },
};

export default async function FeaturesHubPage() {
  const v = assetQuery();
  const [coverage, price] = await Promise.all([getCoverage(), getGenerationPriceRub()]);
  const cost = price
    ? `Приложение и почти все функции бесплатны. Платная только ИИ-генерация: ${price} ₽ за картинку.`
    : "Приложение и почти все функции бесплатны. Платные только ИИ-генерации, их цена видна в приложении.";

  return (
    <div className="home-wrap">
      <JsonLd
        data={{
          "@context": "https://schema.org",
          "@type": "CollectionPage",
          "@id": `${SITE}/features#page`,
          url: `${SITE}/features`,
          name: "Возможности приложения «Благоустрой»",
          inLanguage: "ru-RU",
          isPartOf: { "@id": `${SITE}/#website` },
          about: { "@id": `${SITE}/#app` },
          mainEntity: {
            "@type": "ItemList",
            itemListElement: FEATURE_PAGES.map((page, index) => ({
              "@type": "ListItem",
              position: index + 1,
              name: page.h1,
              url: `${SITE}/features/${page.slug}`,
            })),
          },
        }}
      />
      <JsonLd data={breadcrumbs([["Возможности", "/features"]])} />

      <HomeHeader version={v} current="/features" />

      <main id="home-main">
        <section id="top" className="home-hero feature-hero--text">
          <div className="home-hero-col">
            <h1 className="home-hero-title feature-title">
              Возможности приложения «Благоустрой»
            </h1>
            <p className="home-hero-lead feature-lead">
              «Благоустрой» ведёт через весь ремонт. Он покажет, как будет выглядеть комната, посчитает
              материалы, составит план работ и смету, найдёт товар по фото или обычными словами и
              поможет найти мастера. Приложение бесплатное, для iPhone и Android.
            </p>
            <div className="home-hero-ctas">
              <a
                href="/get?utm_source=site&utm_medium=web&utm_campaign=feature_page&utm_content=hub_hero"
                className="home-hero-btn-primary"
              >
                <Icon name="download" />
                Скачать приложение
              </a>
            </div>
          </div>
        </section>

        <div className="home-inner feature-facts-wrap">
          <FeatureFacts cost={cost} coverage={coverage} />
        </div>

        <section className="home-section home-section--white">
          <div className="home-inner">
            {APP_FEATURE_GROUPS.map((group) => (
              <div className="feature-group" key={group.id}>
                <h2 className="feature-group-title">{group.title}</h2>
                <div className="home-feature-grid">
                  {group.features.map((feature) => {
                    const href = featurePagePath(feature.id);
                    const body = (
                      <>
                        <div className="home-feature-icon" style={{ background: "rgba(29,122,79,0.1)" }}>
                          <Icon name={feature.icon} style={{ color: "#1d7a4f" }} />
                        </div>
                        <h3 className="home-feature-title">{feature.title}</h3>
                        <p className="home-feature-desc">{feature.card}</p>
                      </>
                    );
                    return href ? (
                      <a className="home-feature-card" href={href} key={feature.id}>
                        {body}
                      </a>
                    ) : (
                      <div className="home-feature-card" key={feature.id}>
                        {body}
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        </section>

        <section className="home-section" aria-labelledby="limits-title">
          <div className="home-inner">
            <div className="home-kicker" style={{ color: "#a16207" }}>
              Ограничения и условия
            </div>
            <h2 className="home-h2 home-h2--sm" id="limits-title">
              Что важно знать
            </h2>
            <ul className="home-list feature-list">
              {APP_LIMITS.map((line) => (
                <li key={line}>
                  <Icon name="info" style={{ color: "#a16207" }} />
                  <span className="txt">{line}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      </main>

      <HomeFooter version={v} />
    </div>
  );
}
