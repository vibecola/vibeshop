import { Icon } from "@/components/icons/Icon";
import { formatNumber, pluralize, type ImportDrafts } from "@/lib/catalog-import";

/**
 * Две плашки итога импорта, которые отвечают на вопрос «почему покупатели не
 * видят товар», — общие для мастера и разбора ошибок, чтобы одно и то же не
 * называлось двумя словами.
 *
 * `before` — до подтверждения: товары ещё не записаны, и глаголы будущие.
 */

/** Сколько товаров из черновиков — всего. */
export function draftsTotal(drafts: ImportDrafts | null | undefined): number {
  return drafts ? drafts.noPhotos + drafts.publishOff : 0;
}

/**
 * Товары, которые останутся черновиками, — с причиной.
 *
 * Новый товар импорт пишет черновиком и публикует только после того, как
 * прикрепит фото. Выгрузка без фото давала товар, который не выйдет к
 * покупателям никогда, а экран писал «Всё прошло гладко» — и компания
 * узнавала о черновиках, только не найдя товар на витрине.
 *
 * Названия колонок — только у нашего шаблона (`xlsx`): у фида и у прайса
 * поставщика их нет, и называть их там значило бы отправить человека искать
 * то, чего в его файле не бывает.
 */
export function DraftsNote({
  drafts,
  before,
  templateColumns,
  productsHref,
}: {
  drafts: ImportDrafts;
  before: boolean;
  templateColumns: boolean;
  productsHref: string;
}) {
  const total = draftsTotal(drafts);
  if (total === 0) return null;
  const noun = pluralize(total, ["товар", "товара", "товаров"]);
  return (
    <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3.5">
      <Icon name="draft" className="mt-0.5 shrink-0 text-xl text-amber-600" />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-bold text-neutral-text">
          {before
            ? `${formatNumber(total)} ${pluralize(total, ["новый", "новых", "новых"])} ${noun} ${pluralize(total, ["сохранится", "сохранятся", "сохранятся"])} черновиком`
            : `${formatNumber(total)} ${noun} ${pluralize(total, ["остался", "остались", "остались"])} черновиком`}
        </p>
        <p className="mt-0.5 text-[13px] text-neutral-text-secondary">
          Покупатели черновики не видят.
        </p>
        <ul className="mt-1.5 flex flex-col gap-1 text-[13px] text-neutral-text-secondary">
          {drafts.noPhotos > 0 ? (
            <li>
              <span className="font-bold text-neutral-text">{formatNumber(drafts.noPhotos)}</span>
              {" — нет фото. Без фото товар не публикуется."}
            </li>
          ) : null}
          {drafts.publishOff > 0 ? (
            <li>
              <span className="font-bold text-neutral-text">{formatNumber(drafts.publishOff)}</span>
              {templateColumns
                ? " — в колонке «Опубликовать» стоит «нет»."
                : " — в выгрузке отмечены как неопубликованные."}
            </li>
          ) : null}
        </ul>
        {drafts.noPhotos > 0 ? (
          <p className="mt-2 text-[13px] text-neutral-text-secondary">
            {templateColumns
              ? "Добавьте ссылки на фото в колонки «Фото 1» – «Фото 8» и загрузите файл ещё раз — или добавьте фото в карточке товара и опубликуйте его."
              : "Добавьте фото в выгрузку — или в карточку товара и опубликуйте его."}
          </p>
        ) : null}
        {/* Вкладка «Черновики» показывает только товары с категорией: без неё
            товар лежит в «Ждут категории», и ссылка на пустую вкладку только
            запутала бы. */}
        {!before && drafts.categorized > 0 ? (
          <a
            href={`${productsHref}?status=disabled`}
            className="mt-2 inline-flex items-center gap-1 text-sm font-bold text-primary"
          >
            Посмотреть черновики
            <Icon name="arrow_forward" className="text-base" />
          </a>
        ) : null}
      </div>
    </div>
  );
}

/**
 * Товары, отложенные до выбора категории для их папок.
 *
 * Синим, как в разборе и на пульте: это не сбой, а вопрос к компании. Главная
 * ссылка ведёт на очередь папок («Куда положить товары») — там категория
 * выбирается сразу для всей папки. Вкладка «Ждут категории» в товарах — список
 * по одному товару, и отправлять туда первым делом значило предлагать
 * раскладывать руками то, что решается одним выбором.
 */
export function PendingCategoryNote({
  count,
  before,
  mappingHref,
  productsHref,
}: {
  count: number;
  before: boolean;
  mappingHref: string;
  productsHref: string;
}) {
  return (
    <div className="flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50 p-3.5">
      <Icon name="category" className="mt-0.5 shrink-0 text-xl text-primary" />
      <div className="min-w-0">
        <p className="text-sm font-bold text-neutral-text">
          {formatNumber(count)}{" "}
          {before
            ? pluralize(count, ["товар будет ждать", "товара будут ждать", "товаров будут ждать"])
            : pluralize(count, ["товар ждёт", "товара ждут", "товаров ждут"])}{" "}
          категории
        </p>
        <p className="mt-0.5 text-[13px] text-neutral-text-secondary">
          {before ? "Товары запишутся в каталог" : "Товары записаны в каталог"}, но для их
          папок из выгрузки ещё не выбрана категория, и покупатели их не видят. Выберите
          категорию для папки — и все её товары, кроме черновиков, выйдут на витрину.
        </p>
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
          <a
            href={mappingHref}
            className="inline-flex items-center gap-1 text-sm font-bold text-primary"
          >
            Выбрать категории для папок
            <Icon name="arrow_forward" className="text-base" />
          </a>
          {before ? null : (
            <a
              href={`${productsHref}?status=uncategorized`}
              className="inline-flex items-center gap-1 text-sm font-bold text-primary"
            >
              Посмотреть товары
              <Icon name="arrow_forward" className="text-base" />
            </a>
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * Строки, в которых колонка «Категория» пуста: импорт их не записывает.
 *
 * Без этой плашки мастер говорил «прочитали 2 товара» и дальше рассказывал про
 * один: второй исчезал без единого слова. Так выглядит товар из кабинета, у
 * которого сняли категорию, в файле выгрузки.
 */
export function NoCategoryNote({ count, before }: { count: number; before: boolean }) {
  if (count <= 0) return null;
  const noun = pluralize(count, ["товар", "товара", "товаров"]);
  return (
    <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3.5">
      <Icon name="warning" className="mt-0.5 shrink-0 text-xl text-amber-600" />
      <div className="min-w-0">
        <p className="text-sm font-bold text-neutral-text">
          {formatNumber(count)} {noun}{" "}
          {before
            ? pluralize(count, ["будет пропущен", "будут пропущены", "будут пропущены"])
            : pluralize(count, ["пропущен", "пропущены", "пропущены"])}
          : не указана категория
        </p>
        <p className="mt-0.5 text-[13px] text-neutral-text-secondary">
          В колонке «Категория» у {count === 1 ? "этой строки" : "этих строк"} пусто, и импорт{" "}
          {before ? "не запишет" : "не записал"} {count === 1 ? "её" : "их"}: что уже есть в
          каталоге — останется как было. Впишите название своей папки или номер категории вида
          [#123] и загрузите файл ещё раз.
        </p>
      </div>
    </div>
  );
}

/**
 * Защита автосинка пропустила удаление отсутствующих товаров (`finalize.skipped_reason`).
 */
export function FinalizeSkippedNote({
  reason,
  blindSources = [],
}: {
  reason: string | null | undefined;
  blindSources?: string[];
}) {
  if (!reason) return null;
  let description = "Старые товары не удалялись — сработала защита импорта.";
  if (reason === "nothing_written") {
    description =
      "Ни один товар из выгрузки не попал в сопоставленную категорию, поэтому старые товары не удалялись. Сопоставьте категории и повторите синхронизацию.";
  } else if (reason === "incomplete_read") {
    description =
      "Часть файла не удалось разобрать, поэтому старые товары не удалялись, чтобы не потерять лишнее. Исправьте замечания и повторите.";
  } else if (reason === "sibling_without_skus") {
    const names = blindSources.length ? ` (${blindSources.join(", ")})` : "";
    description = `Другой источник каталога${names} ещё ни разу не синхронизировался успешно, поэтому удаление отложено, чтобы не задеть его товары.`;
  }
  return (
    <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3.5">
      <Icon name="shield" className="mt-0.5 shrink-0 text-xl text-amber-600" />
      <div className="min-w-0">
        <p className="text-sm font-bold text-neutral-text">
          Удаление отсутствующих товаров пропущено
        </p>
        <p className="mt-0.5 text-[13px] text-neutral-text-secondary">{description}</p>
      </div>
    </div>
  );
}
