/* eslint-disable @next/next/no-img-element */
import type { Metadata } from "next";
import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";

import { ArticleBlocks, blocksShowPhoto } from "@/components/articles/ArticleBlocks";
import { CoverImage } from "@/components/articles/CoverImage";
import { Icon } from "@/components/icons";
import { JsonLd } from "@/components/JsonLd";
import { installHref } from "@/lib/appstore";
import { plainText } from "@/lib/article-html";
import type { ArticleBlock } from "@/lib/articles";
import { SITE_ORIGIN } from "@/lib/env";
import {
  loadOtherArticles,
  loadPublicArticle,
  type ArticleCard,
  type PublicArticle,
} from "@/lib/public-articles";
import { articlePath, idFromSegment } from "@/lib/public-url";
import { SITE, breadcrumbs } from "@/lib/schema";
import { OG_BANNER } from "@/lib/seo";
import { clamp } from "@/lib/shortlinks";

import { PublicFrame } from "../../components/PublicFrame";
import { CopyLinkButton } from "./CopyLinkButton";

/**
 * Публичная статья: `/articles/{слова}-{id}`.
 *
 * Страница серверная целиком, в браузере живёт только кнопка копирования ссылки.
 * Текст обязан быть в HTML: ради него страница и существует.
 *
 * **Живёт в кэше пять минут.** Ручка статьи прибавляет счётчик просмотров на
 * каждый вызов (`lib/public-articles.ts`), и без кэша его накручивал бы каждый
 * краулер. Цена — снятая с публикации статья отвечает ещё до пяти минут, а
 * подешевевший товар в ней показывается со старой ценой столько же.
 *
 * **Адрес сверяется с заголовком.** Номер ищет статью, слова только подпись:
 * адрес со старыми или чужими словами получает 308 на правильный. Так
 * переименование не ломает ссылок, и у статьи один адрес в индексе.
 *
 * Шапка, подвал, путь по сайту и зелёный акцент — `PublicFrame`, общий с
 * товаром.
 */

// Литерал, а не константа из модуля: Next читает его статически.
export const revalidate = 300;

type Props = { params: Promise<{ slug: string }> };

async function resolveArticle(params: Props["params"]): Promise<PublicArticle> {
  const { slug } = await params;
  const id = idFromSegment(slug);
  if (id === null) notFound();

  const loaded = await loadPublicArticle(id);
  if (loaded.state === "missing") notFound();
  // «Не знаем» — это 5xx, а не 404: краулер повторит позже и не выкинет живой
  // адрес. Уже собранную страницу Next при такой ошибке пересборки отдаёт
  // дальше, так что человек увидит ошибку только на самом первом рендере.
  if (loaded.state === "unavailable") {
    throw new Error(`api-server не отдал статью ${id}: ${loaded.reason}`);
  }

  const canonical = articlePath(loaded.article.id, loaded.article.title);
  if (`/articles/${slug}` !== canonical) permanentRedirect(canonical);
  return loaded.article;
}

/** Первое, что говорит о статье: подводка автора, иначе первый абзац. */
function describe(article: PublicArticle): string {
  const firstParagraph = article.blocks.find(
    (block) => block.type === "paragraph" && plainText(block.data.text),
  );
  const fallback =
    firstParagraph?.type === "paragraph" ? plainText(firstParagraph.data.text) : "";
  return (
    clamp(article.excerpt, 160) ??
    clamp(fallback, 160) ??
    "Статья о ремонте и обустройстве дома на «Благоустрой»."
  );
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const article = await resolveArticle(params);
  const path = articlePath(article.id, article.title);
  const description = describe(article);
  const images = article.coverUrl ? [{ url: article.coverUrl, alt: article.title }] : [OG_BANNER];

  return {
    // absolute: у корневого layout шаблон «%s — Благоустрой», а хвост здесь свой.
    title: { absolute: `${article.title} — Благоустрой` },
    description,
    alternates: { canonical: path },
    robots: { index: true, follow: true, "max-image-preview": "large", "max-snippet": -1 },
    openGraph: {
      type: "article",
      siteName: "Благоустрой",
      locale: "ru_RU",
      title: article.title,
      description,
      url: path,
      images,
      ...(article.publishedAt ? { publishedTime: article.publishedAt } : {}),
      ...(article.author.name ? { authors: [article.author.name] } : {}),
    },
    twitter: { card: "summary_large_image" },
  };
}

const MONTHS = [
  "января", "февраля", "марта", "апреля", "мая", "июня",
  "июля", "августа", "сентября", "октября", "ноября", "декабря",
];

/**
 * «12 сентября 2026» по Москве.
 *
 * Руками, а не `toLocaleDateString("ru-RU")`: образ собран на node:alpine, где
 * ICU бывает урезана без русской локали, и дата молча стала бы английской. Сдвиг
 * на три часа постоянный: летнего времени в Москве нет.
 */
function formatDate(iso: string | null): string | null {
  if (!iso) return null;
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return null;
  const moscow = new Date(ms + 3 * 60 * 60 * 1000);
  return `${moscow.getUTCDate()} ${MONTHS[moscow.getUTCMonth()]} ${moscow.getUTCFullYear()}`;
}

type OutlineItem = { blockId: string; id: string; text: string };

/** Оглавление: заголовки разделов (второго уровня) с непустым текстом. */
function outlineOf(blocks: ArticleBlock[]): OutlineItem[] {
  let index = 0;
  return blocks.flatMap((block) => {
    if (block.type !== "header" || block.data.level !== 2) return [];
    const text = plainText(block.data.text);
    if (!text) return [];
    index += 1;
    return [{ blockId: block.id, id: `section-${index}`, text }];
  });
}

/**
 * Автор статьи. Статья редакции подписана «Редакция Благоустрой», и разметка
 * называла её человеком (`Person`) с этим именем — для поисковика это
 * несуществующий автор. Её автор — сама организация, та же сущность по `@id`,
 * что на главной. Статья специалиста — человек, как была.
 */
function authorSchema(article: PublicArticle) {
  if (article.createdByAdmin) {
    return {
      author: {
        "@type": "Organization",
        "@id": `${SITE}/#organization`,
        name: "Благоустрой",
        url: `${SITE}/`,
      },
    };
  }
  return article.author.name ? { author: { "@type": "Person", name: article.author.name } } : {};
}

function articleSchema(article: PublicArticle, url: string) {
  return {
    "@context": "https://schema.org",
    "@type": "Article",
    "@id": `${url}#article`,
    mainEntityOfPage: url,
    url,
    // Google обрезает заголовок разметки на 110 символах и ругается на длинные.
    headline: article.title.slice(0, 110),
    description: describe(article),
    inLanguage: "ru-RU",
    ...(article.coverUrl ? { image: [article.coverUrl] } : {}),
    ...(article.publishedAt ? { datePublished: article.publishedAt } : {}),
    ...authorSchema(article),
    // Та же сущность, что на главной: одно `@id`, одно имя.
    publisher: {
      "@type": "Organization",
      "@id": `${SITE}/#organization`,
      name: "Благоустрой",
      url: `${SITE}/`,
    },
  };
}

/** Вопросы с ответами из блоков «Частые вопросы». Без ответа вопрос не годится. */
function faqSchema(blocks: ArticleBlock[], url: string) {
  const items = blocks.flatMap((block) =>
    block.type === "faq" ? block.data.items.filter((item) => item.q.trim() && item.a.trim()) : [],
  );
  if (!items.length) return null;
  return {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    "@id": `${url}#faq`,
    mainEntity: items.map((item) => ({
      "@type": "Question",
      name: item.q,
      acceptedAnswer: { "@type": "Answer", text: item.a },
    })),
  };
}

export default async function ArticlePage({ params }: Props) {
  const article = await resolveArticle(params);
  const path = articlePath(article.id, article.title);
  const url = `${SITE_ORIGIN}${path}`;
  const outline = outlineOf(article.blocks);
  const withOutline = outline.length >= 2;
  const anchors = Object.fromEntries(outline.map((item) => [item.blockId, item.id]));
  const others = await loadOtherArticles(article.id);
  const date = formatDate(article.publishedAt);
  const faq = faqSchema(article.blocks, url);

  return (
    <PublicFrame trail={[article.title]}>
      <JsonLd data={articleSchema(article, url)} />
      <JsonLd data={breadcrumbs([[article.title, path]])} />
      {faq ? <JsonLd data={faq} /> : null}

      <article className="lg:max-w-[1004px]">
        <header className="flex max-w-[800px] flex-col gap-4">
          <p className="text-[13px] font-bold uppercase tracking-[0.12em] text-primary">Статья</p>
          <h1 className="text-[30px] font-bold leading-[1.15] tracking-[-0.02em] [text-wrap:balance] md:text-[44px] md:leading-[1.12]">
            {article.title}
          </h1>
          {article.excerpt ? (
            <p className="text-[17px] leading-[1.55] text-neutral-text-secondary [text-wrap:pretty] md:text-xl">
              {article.excerpt}
            </p>
          ) : null}
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 pt-1">
            {article.author.name ? <Byline article={article} /> : null}
            <div className="flex flex-wrap items-center gap-x-4 text-[13px] text-neutral-text-secondary">
              {date && article.publishedAt ? (
                <time dateTime={article.publishedAt}>{date}</time>
              ) : null}
              {article.readingMinutes > 0 ? (
                <span className="inline-flex items-center gap-1">
                  <Icon name="schedule" className="text-base" />
                  {article.readingMinutes} мин чтения
                </span>
              ) : null}
              {/* Копируется короткая ссылка `/a/`, а не адрес страницы: у кого
                  стоит приложение, она откроет статью сразу в нём, у
                  остальных `/a/` переадресует сюда же. */}
              <CopyLinkButton url={article.appPath ? `${SITE_ORIGIN}${article.appPath}` : url} />
            </div>
          </div>
        </header>

        {article.coverUrl && !blocksShowPhoto(article.blocks, article.coverUrl) ? (
          // Без рамки: снимок встаёт в своих пропорциях, как фото в теле статьи.
          // Размеров обложки API не отдаёт, поэтому ориентацию решает сам файл:
          // горизонтальный упирается в ширину, вертикальный в высоту.
          <figure className="mt-5 md:mt-8">
            <img
              src={article.coverUrl}
              alt={`Обложка статьи «${article.title}»`}
              fetchPriority="high"
              className="mx-auto block h-auto max-h-[75svh] w-auto max-w-full rounded-xl md:max-h-[720px] md:rounded-[20px]"
            />
          </figure>
        ) : null}

        <div
          className={`mt-6 md:mt-8 ${
            withOutline ? "lg:grid lg:grid-cols-[220px_minmax(0,720px)] lg:gap-16" : ""
          }`}
        >
          {withOutline ? <Outline items={outline} /> : null}

          <div className="public-prose min-w-0 max-w-[720px]">
            <ArticleBlocks blocks={article.blocks} anchors={anchors} />
            <AppPanel article={article} />
            {article.author.specialistId !== null && article.author.name ? (
              <AuthorCard article={article} />
            ) : null}
          </div>
        </div>
      </article>

      {others.length > 0 ? <OtherArticles cards={others} /> : null}
    </PublicFrame>
  );
}

function AuthorAvatar({ src, size }: { src: string | null; size: "sm" | "lg" }) {
  const box = size === "lg" ? "size-14" : "size-10";
  return src ? (
    <img src={src} alt="" className={`${box} shrink-0 rounded-full bg-[#e6e9ec] object-cover`} />
  ) : (
    <span
      className={`${box} flex shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary`}
    >
      <Icon name="person" className={size === "lg" ? "text-[28px]" : "text-xl"} />
    </span>
  );
}

/** Автор под заголовком. Специалиста ведёт в его карточку, редакцию никуда. */
function Byline({ article }: { article: PublicArticle }) {
  const body = (
    <>
      <AuthorAvatar src={article.author.avatar} size="sm" />
      <span className="text-[15px] font-bold">{article.author.name}</span>
    </>
  );
  return article.author.specialistId !== null ? (
    <Link
      href={`/e/${article.author.specialistId}`}
      className="flex items-center gap-2.5 transition-colors duration-fast ease-out hover:text-primary"
    >
      {body}
    </Link>
  ) : (
    <div className="flex items-center gap-2.5">{body}</div>
  );
}

/**
 * Оглавление слева на широком экране.
 *
 * На телефоне его нет: там путь один, вниз, а список разделов над текстом
 * отодвинул бы сам текст на экран ниже. Липнет под шапкой (72px) с запасом.
 */
function Outline({ items }: { items: OutlineItem[] }) {
  return (
    <nav aria-label="Разделы статьи" className="hidden lg:block">
      <div className="sticky top-24 flex flex-col gap-3 pt-7">
        <p className="text-xs font-bold uppercase tracking-[0.12em] text-neutral-text-secondary">
          В статье
        </p>
        <ol className="flex flex-col border-l-2 border-[#e3e7eb]">
          {items.map((item) => (
            <li key={item.id}>
              <a
                href={`#${item.id}`}
                className="-ml-0.5 block border-l-2 border-transparent py-1.5 pl-3.5 text-sm leading-snug text-neutral-text-secondary transition-colors duration-fast ease-out hover:border-primary hover:text-neutral-text"
              >
                {item.text}
              </a>
            </li>
          ))}
        </ol>
      </div>
    </nav>
  );
}

/**
 * Приглашение в приложение после текста.
 *
 * После статьи, а не над ней: человек пришёл из поиска за текстом, и кнопка
 * магазина перед текстом читается как стена. Дочитавший уже знает, зачем ему
 * приложение. Ведёт в магазин через `/get` (`installHref`): короткая ссылка
 * своего домена приложение не открывает, а переадресует обратно сюда.
 */
function AppPanel({ article }: { article: PublicArticle }) {
  return (
    <section className="mt-10 flex flex-col gap-5 rounded-2xl bg-primary p-6 text-white md:flex-row md:items-center md:gap-6 md:p-7">
      <div className="flex flex-1 flex-col gap-2">
        <h2 className="text-xl font-bold tracking-[-0.01em] md:text-[22px]">
          Сохраните статью в приложении
        </h2>
        <p className="text-[15px] leading-[1.55] text-white/85">
          {article.author.specialistId !== null
            ? "Там же портфолио автора и товары из каталога."
            : "Там же идеи интерьеров и товары из каталога."}{" "}
          Товар можно примерить на фото своей комнаты.
        </p>
      </div>
      <div className="flex flex-col items-stretch gap-2 md:items-center">
        <a
          href={installHref("article_panel")}
          className="inline-flex h-12 items-center justify-center gap-2 whitespace-nowrap rounded-[14px] bg-white px-6 text-[15px] font-bold text-primary transition-colors duration-fast ease-out hover:bg-white/90"
        >
          <Icon name="download" className="text-xl" />
          Скачать приложение
        </a>
        <span className="text-center text-xs text-white/75">Бесплатно для iOS и Android</span>
      </div>
    </section>
  );
}

function AuthorCard({ article }: { article: PublicArticle }) {
  return (
    <section className="mt-5 flex flex-col gap-4 rounded-2xl border border-neutral-border bg-white p-5 sm:flex-row sm:items-center">
      <div className="flex min-w-0 flex-1 items-center gap-4">
        <AuthorAvatar src={article.author.avatar} size="lg" />
        <div className="flex min-w-0 flex-col gap-0.5">
          <p className="text-xs font-bold uppercase tracking-[0.08em] text-neutral-text-secondary">
            Автор
          </p>
          <p className="text-lg font-bold leading-snug">{article.author.name}</p>
        </div>
      </div>
      <Link
        href={`/e/${article.author.specialistId}`}
        className="inline-flex h-11 items-center justify-center rounded-xl border border-neutral-border bg-white px-4 text-sm font-bold text-primary transition-colors duration-fast ease-out hover:border-primary"
      >
        Портфолио автора
      </Link>
    </section>
  );
}

/**
 * Соседние статьи. На телефоне строками с миниатюрой, а не плитками: плитка с
 * обложкой во всю ширину занимает экран на одну статью, строка показывает все
 * три сразу.
 */
function OtherArticles({ cards }: { cards: ArticleCard[] }) {
  return (
    <section
      aria-labelledby="other-articles"
      className="mt-14 border-t border-neutral-border pt-10 lg:max-w-[1004px]"
    >
      <h2 id="other-articles" className="mb-5 text-2xl font-bold tracking-[-0.01em]">
        Другие статьи
      </h2>
      <ul className="grid gap-2.5 sm:grid-cols-2 sm:gap-4 lg:grid-cols-3">
        {cards.map((card) => (
          <li key={card.id}>
            <Link
              href={card.path}
              className="flex h-full items-center gap-3 overflow-hidden rounded-2xl border border-neutral-border bg-white p-2.5 transition-colors duration-fast ease-out hover:border-primary/40 sm:flex-col sm:items-stretch sm:gap-0 sm:p-0"
            >
              <span className="relative block h-[66px] w-[88px] shrink-0 overflow-hidden rounded-[10px] bg-[#e6e9ec] sm:aspect-[16/10] sm:h-auto sm:w-full sm:rounded-none">
                {card.coverUrl ? <CoverImage src={card.coverUrl} loading="lazy" /> : null}
              </span>
              <span className="flex min-w-0 flex-1 flex-col gap-1 sm:gap-1.5 sm:p-4">
                <span className="text-[15px] font-bold leading-snug sm:text-base">{card.title}</span>
                {card.readingMinutes > 0 ? (
                  <span className="text-[13px] text-neutral-text-secondary">
                    {card.readingMinutes} мин чтения
                  </span>
                ) : null}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
