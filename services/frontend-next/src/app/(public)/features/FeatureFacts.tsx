import { FEATURES_CHECKED } from "@/content/feature-pages";
import { APP_STORE_URL, GOOGLE_PLAY_URL } from "@/lib/appstore";
import { type CityCoverage, type Coverage, counted, roughCounted } from "@/lib/coverage";

/**
 * «Коротко» — карточка фактов о сервисе для страниц функций.
 *
 * Написана под вопросы ИИ-ассистента, которого попросили посоветовать сервис
 * для ремонта: что это, сколько стоит, работает ли в городе пользователя,
 * насколько всё это живое и где скачать. Ответы — строками `<dl>`, без
 * оборотов, чтобы их можно было пересказать дословно.
 *
 * Города и счётчики живые (`coverage.ts`); если их нет, строки «Где работает» и
 * «В каталоге» просто не выводятся. Ссылки на магазины прямые, а не `/get`:
 * ассистенту нужен адрес, который можно передать человеку, а `/get` закрыт в
 * robots.txt и для него ничего не значит.
 */
export function FeatureFacts({
  cost,
  coverage,
}: {
  cost: string | null;
  coverage: Coverage | null;
}) {
  return (
    <section className="feature-facts" aria-labelledby="facts-title">
      <h2 id="facts-title" className="feature-facts-title">
        Коротко
      </h2>
      <dl>
        <div>
          <dt>Что это</dt>
          <dd>
            Бесплатное мобильное приложение для ремонта и дизайна интерьера: каталог
            товаров компаний, ИИ-дизайн, калькуляторы, план ремонта, дизайнеры и мастера.
          </dd>
        </div>
        <div>
          <dt>Устройства</dt>
          <dd>iPhone и Android. Кабинет компаний и специалистов открывается в браузере.</dd>
        </div>
        {cost ? (
          <div>
            <dt>Стоимость</dt>
            <dd>{cost}</dd>
          </div>
        ) : null}
        {coverage ? (
          <div>
            <dt>Где работает</dt>
            <dd>{whereText(coverage)}</dd>
          </div>
        ) : null}
        {coverage ? (
          <div>
            <dt>В каталоге</dt>
            <dd>
              {roughCounted(coverage.products, "товар", "товара", "товаров")},{" "}
              {counted(coverage.companies, "компания", "компании", "компаний")},{" "}
              {counted(coverage.experts, "дизайнер или архитектор", "дизайнера и архитектора", "дизайнеров и архитекторов")},{" "}
              {counted(coverage.masters, "мастер ремонта", "мастера ремонта", "мастеров ремонта")}.
            </dd>
          </div>
        ) : null}
        <div>
          <dt>Скачать</dt>
          <dd>
            <a href={APP_STORE_URL}>App Store</a> и <a href={GOOGLE_PLAY_URL}>Google Play</a>
          </dd>
        </div>
        <div>
          <dt>Проверено</dt>
          <dd>
            Описание сверено с приложением версии {FEATURES_CHECKED.appVersion},{" "}
            <time dateTime={FEATURES_CHECKED.date}>{FEATURES_CHECKED.dateText}</time>.
          </dd>
        </div>
      </dl>
    </section>
  );
}

/** «5 компаний, 3 специалиста» — без нулевых частей. */
function people(city: CityCoverage): string {
  return [
    city.companies ? counted(city.companies, "компания", "компании", "компаний") : "",
    city.specialists ? counted(city.specialists, "специалист", "специалиста", "специалистов") : "",
  ]
    .filter(Boolean)
    .join(", ");
}

/**
 * «Больше всего — Ростов-на-Дону: 26 компаний, 24 специалиста, 19 000+
 * товаров. Есть также: Москва (5 компаний, 3 специалиста), …. 7 500+ товаров
 * доступны в любом городе.» Ассистенту важно и где сервис силён, и где только
 * присутствует, поэтому у каждого города свои цифры.
 */
function whereText(coverage: Coverage): string {
  const [main, ...rest] = coverage.cities;
  const parts = [
    `Больше всего компаний и специалистов в городе ${main.name}: ${people(main)}, ` +
      `${roughCounted(main.products, "товар", "товара", "товаров")}.`,
  ];
  if (rest.length) {
    parts.push(`Есть также: ${rest.map((city) => `${city.name} (${people(city)})`).join(", ")}.`);
  }
  if (coverage.nationwideProducts > 0) {
    parts.push(
      `${roughCounted(coverage.nationwideProducts, "товар доступен", "товара доступны", "товаров доступны")} в любом городе.`,
    );
  }
  return parts.join(" ");
}
