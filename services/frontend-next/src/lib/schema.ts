import { SITE_ORIGIN } from "./env";

/**
 * Общие куски разметки schema.org.
 *
 * Организация описана в трёх местах — на главной, в «О проекте» и в контактах —
 * и во всех трёх под одним `@id`. Для поисковика это одна сущность, у которой
 * на разных страницах раскрыты разные свойства; разъехавшиеся name или taxID
 * при этом читаются как две разные организации. Поэтому базовая часть здесь
 * одна, а страница добавляет только своё.
 */
export const SITE = SITE_ORIGIN;

/**
 * Профили той же сущности на других площадках. По ним поисковик и ИИ-ассистенты
 * склеивают сайт, приложение и журнал «БЛАГОустройство» (сайт blagoprof.ru,
 * канал t.me/erablaga) в одно целое; без этого журнал с многолетней историей и
 * сайт 2025 года для них — разные организации.
 *
 * Только адреса, которые проверены и принадлежат владельцу (2026-11-30). VK и
 * RuStore добавлять, когда появятся: мёртвая ссылка в `sameAs` хуже никакой.
 */
const SAME_AS = [
  "https://apps.apple.com/app/apple-store/id6761910488",
  "https://play.google.com/store/apps/details?id=com.blagoustroy.app",
  "https://blagoprof.ru/",
  "https://t.me/erablaga",
];

/**
 * Базовая карточка владельца сервиса.
 *
 * В `logo` намеренно нет `?v=`: для поисковика это идентификатор сущности, а не
 * ссылка на статику, и он должен быть стабильным между деплоями.
 */
export function organization(extra: Record<string, unknown> = {}) {
  return {
    "@type": "Organization",
    "@id": `${SITE}/#organization`,
    name: "Благоустрой",
    legalName: "Индивидуальный предприниматель Скорикова Светлана Сергеевна",
    taxID: "616843421207",
    email: "erablaga@mail.ru",
    url: `${SITE}/`,
    logo: {
      "@type": "ImageObject",
      url: `${SITE}/pwa/apple-touch-icon.png`,
    },
    sameAs: SAME_AS,
    ...extra,
  };
}

/** Вариант со страницы «О проекте»: одна точка контакта, без ОГРНИП. */
export const ORGANIZATION = organization({
  contactPoint: {
    "@type": "ContactPoint",
    contactType: "customer support",
    email: "erablaga@mail.ru",
    availableLanguage: "ru",
  },
});

/**
 * Хлебные крошки. Первый элемент — всегда «Главная»: она корень, и на самой
 * главной такого блока нет.
 */
export function breadcrumbs(trail: Array<[name: string, path: string]>) {
  return {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: [
      { "@type": "ListItem", position: 1, name: "Главная", item: `${SITE}/` },
      ...trail.map(([name, path], index) => ({
        "@type": "ListItem",
        position: index + 2,
        name,
        item: `${SITE}${path}`,
      })),
    ],
  };
}
