"use client";

import { ObjectsPanel, type ObjectsTab } from "@/components/analytics/ObjectsPanel";
import { ProductRows } from "@/components/analytics/ProductRows";
import { useAnalyticsScope } from "@/components/analytics/scope";
import { SortControl } from "@/components/analytics/SortControl";
import { StatGrid } from "@/components/analytics/Stats";
import { VideosTable } from "@/components/analytics/VideosTable";
import {
  SORTS,
  VIDEO_SORTS,
  WEAK_CTR,
  WEAK_RETENTION,
  type ProductRow,
  type ProductsSummary,
  type Sort,
  type VideoRow,
  type VideoSort,
  type VideoSummary,
} from "@/lib/analytics";
import { num, pctOrDash, plural, watchTime } from "@/lib/format";

/**
 * Товары и ролики компании — вкладки одной карточки.
 *
 * Каркас общий со специалистом (`ObjectsPanel`), здесь только наполнение
 * вкладок. Вкладки «Статьи» у компании нет и не будет: статья принадлежит
 * специалисту или редакции, у `mydb.articles` нет `company_id` вовсе — рисовать
 * пустую вкладку значило бы обещать раздел, которого в кабинете не существует.
 *
 * Обе вкладки на месте всегда, и роликов это касается тоже: «Видео» есть в
 * кабинете у каждой компании, значит вкладка отвечает не «раздела нет», а
 * «роликов вы ещё не выкладывали». Это разные вещи, и второе надо сказать
 * словами: спрятанная вкладка выглядела бы так, будто отчёт про ролики
 * компании вообще не считает. У специалиста правило обратное (пустая вкладка
 * статей не рисуется вовсе) ровно потому, что писать статьи он не обязан, а
 * снимать ролики компания как раз может в любой момент.
 *
 * Пустых состояний у роликов два, и путать их нельзя. «Роликов нет ни одного» —
 * факт о кабинете, и тогда на вкладке нет ни плиток, ни сортировки, ни таблицы:
 * нули там были бы честными, но отвечали бы на незаданный вопрос. «Ролики есть,
 * а за период их не показывали» — факт о периоде, и это уже пустая таблица со
 * своим текстом.
 *
 * Сортировка у каждой вкладки своя, и считает её сервер: у долей он прячет
 * строки, которым не хватило показов, и повторять этот порог в браузере значило
 * бы держать одно правило в двух языках.
 */

export function ObjectsCard({
  items,
  summary,
  sort,
  onSort,
  videos,
  video,
  videoSort,
  onVideoSort,
}: {
  items: ProductRow[];
  summary: ProductsSummary | undefined;
  sort: Sort;
  onSort: (sort: Sort) => void;
  videos: VideoRow[];
  video: VideoSummary | undefined;
  videoSort: VideoSort;
  onVideoSort: (sort: VideoSort) => void;
}) {
  const { basePath } = useAnalyticsScope();

  // Ни одного ролика в кабинете. Не то же самое, что «за период не показывали»:
  // ниже у этих двух состояний разные экраны.
  const noVideos = !video || video.objects === 0;

  const tabs: ObjectsTab[] = [
    {
      value: "products",
      label: "Товары",
      title: "Товары в цифрах",
      hint: SORTS.find((option) => option.value === sort)?.hint ?? "",
      // Состав каталога — из mydb, а не из аналитики. Живёт в подзаголовке, а
      // не отдельными плитками: это справка о том, что вообще может
      // показываться, а не результат периода.
      subtitle: summary
        ? `${num(summary.objects)} в каталоге · ${num(summary.published)} опубликовано · ${num(summary.drafts)} черновиков`
        : null,
      sorts: (
        <SortControl
          ariaLabel="Сортировка товаров"
          options={SORTS}
          value={sort}
          onChange={onSort}
        />
      ),
      rows: <ProductRows items={items} sort={sort} />,
      footer: items.some((item) => item.ctr !== null && item.ctr < WEAK_CTR)
        ? "Оранжевым отмечены строки, где из ста показов открывают меньше трёх. Обычно дело в том, что видно снаружи: обложка, название, цена."
        : null,
      // Порог значимости сервер применяет только к сортировкам по долям
      // (`ctr`, `low_ctr`, `low_cart`). Для «больше всего открытий» и «чаще
      // показывают» он прятал бы товары, у которых показов мало, а открытий
      // достаточно, — и объяснять там пустой список порогом значило бы
      // называть причину, которой нет: событий не было вовсе.
      empty: items.length
        ? null
        : sort === "unseen"
          ? "Товаров без показов за период нет: каталог показывали целиком."
          : sort === "ctr" || sort === "low_ctr" || sort === "low_cart"
            ? "Сюда попадают товары, которые показывали достаточно часто, иначе проценты в строке ничего не значат. Пока таких нет."
            : "За этот период по вашим товарам событий не было. Числа появятся через день-два после первых показов в ленте и поиске.",
      href: `${basePath}/products`,
      linkLabel: "Все товары",
    },
    {
      value: "videos",
      label: "Ролики",
      title: "Ролики в цифрах",
      hint: noVideos
        ? "Как смотрят ваши ролики: показы карточки в ленте, запуски плеера и досмотры."
        : (VIDEO_SORTS.find((option) => option.value === videoSort)?.hint ?? ""),
      subtitle:
        noVideos || !video
          ? null
          : `${plural(video.objects, "ролик", "ролика", "роликов")} в каталоге · ${num(
              video.completions,
            )} досмотрели до конца · всего смотрели ${watchTime(video.watch_time_ms)}`,
      sorts: noVideos ? null : (
        <SortControl
          ariaLabel="Сортировка роликов"
          options={VIDEO_SORTS}
          value={videoSort}
          onChange={onVideoSort}
        />
      ),
      // Плитки итога есть только у роликов, и это не забытая симметрия.
      // Итог по товарам стоит наверху экрана большим числом с чипами
      // (`DetailHero`), а итога по роликам там нет и быть не может: чипы
      // считают один набор объектов, и подмешать в них четвёртое число из
      // другого набора значило бы сложить показы товаров с показами роликов.
      // Кроме этих плиток общие числа роликов на экране не появляются нигде.
      rows:
        noVideos || !video ? null : (
          <>
            <div className="mt-5">
              <StatGrid
                cells={[
                  {
                    key: "card_impressions",
                    label: "Показы",
                    value: num(video.card_impressions),
                    hint: "карточка ролика попалась на глаза",
                  },
                  {
                    key: "video_impressions",
                    label: "Запуски",
                    value: num(video.video_impressions),
                    hint: "ролик начал играть",
                  },
                  {
                    key: "views",
                    label: "Просмотры",
                    value: num(video.views),
                    hint: "досмотрели дольше порога",
                  },
                  {
                    key: "retention",
                    label: "Досматривают",
                    // Считается от ЗАПУСКОВ, а не от показов: у видео
                    // «просмотр» это досмотр дольше порога, и делить его на
                    // показы карточки значило бы смешивать два разных
                    // знаменателя.
                    value: pctOrDash(video.retention),
                    hint: "из запусков досмотрели дольше порога",
                    tone: "accent",
                  },
                ]}
              />
            </div>
            <VideosTable items={videos} sort={videoSort} />
          </>
        ),
      // Легенда оранжевого — только когда такая строка на экране правда есть:
      // объяснять цвет, которого не видно, значит добавлять шум к отчёту. То
      // же правило у товаров строкой выше.
      footer: noVideos
        ? null
        : [
            videos.some(
              (item) =>
                item.retention !== null && item.retention < WEAK_RETENTION,
            )
              ? "Оранжевым отмечено, где из ста запусков досматривают меньше двадцати."
              : null,
            "Просмотром у видео считается досмотр, а не запуск. Поэтому запусков всегда больше. Складывать запуски с показами карточки нельзя: это разные числа.",
          ]
            .filter(Boolean)
            .join(" "),
      // Текст про пустой кабинет, а не про пустой период: числа тут ни при чём,
      // считать пока нечего. Про период говорит своим текстом сама таблица.
      empty: noVideos
        ? "Роликов пока нет. Их добавляют в разделе «Видео», и через день-два после публикации здесь появятся показы, запуски и досмотры."
        : null,
      // Кнопки «Все ролики» на пустом кабинете нет: открывать ей нечего, и
      // человек ушёл бы с отчёта на такой же пустой список.
      href: noVideos ? undefined : `${basePath}/videos`,
      linkLabel: "Все ролики",
    },
  ];

  // `id` — цель ссылки «Вся аналитика» со страницы товара: возвращаться надо к
  // списку, из которого товар и открыли, а не к началу экрана — иначе к
  // следующему товару приходится каждый раз пролистывать всю сводку. Вкладка по
  // умолчанию как раз товары, так что якорь приводит туда же, куда приводил.
  return <ObjectsPanel id="products" tabs={tabs} />;
}
