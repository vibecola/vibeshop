"use client";

import { ArticlesTable, VideosTable } from "@/components/analytics/content";
import { ObjectsPanel, type ObjectsTab } from "@/components/analytics/ObjectsPanel";
import { PillGroup } from "@/components/analytics/SegmentedControl";
import { num, plural } from "@/lib/format";
import {
  CONTENT_ARTICLE_SORTS,
  CONTENT_PREVIEW_LIMIT,
  CONTENT_VIDEO_SORTS,
  PROJECT_SORTS,
  WEAK_CTR,
  type ArticleRow,
  type ArticleSort,
  type ProjectRow,
  type ProjectSort,
  type ProjectsSummary,
  type VideoContentRow,
  type VideoSort,
} from "@/lib/expert-analytics";

import { ProjectRows, emptyText } from "./ui";

/**
 * Работы, статьи и ролики специалиста — вкладки одной карточки.
 *
 * Каркас общий с компанией (`ObjectsPanel`), здесь только наполнение вкладок.
 *
 * Вкладка не рисуется вовсе, пока публиковать нечего: статьи и ролики есть не у
 * каждого специалиста, а пустая вкладка «Статьи» читалась бы как поломка
 * отчёта, а не как факт о кабинете. Работы стоят первыми и не исчезают никогда:
 * это то, ради чего экран открывают, и пустой список работ здесь говорит о
 * периоде, а не об отсутствии раздела.
 *
 * Сортировка у каждой вкладки своя, и считает её сервер — как и на полных
 * списках. Отсортировать приехавшие строки на месте было бы дешевле, но у долей
 * сервер прячет строки, которым не хватило показов, и повторять этот порог в
 * браузере значило бы держать одно правило в двух языках.
 */

export function ObjectsCard({
  projects,
  summary,
  projectSort,
  onProjectSort,
  articles,
  articleSort,
  onArticleSort,
  videos,
  videoSort,
  onVideoSort,
}: {
  projects: ProjectRow[];
  summary: ProjectsSummary | undefined;
  projectSort: ProjectSort;
  onProjectSort: (sort: ProjectSort) => void;
  articles: ArticleRow[];
  articleSort: ArticleSort;
  onArticleSort: (sort: ArticleSort) => void;
  videos: VideoContentRow[];
  videoSort: VideoSort;
  onVideoSort: (sort: VideoSort) => void;
}) {
  const tabs: ObjectsTab[] = [
    {
      value: "projects",
      label: "Работы",
      title: "Работы в цифрах",
      hint: hintOf(PROJECT_SORTS, projectSort),
      // Состав портфолио — из mydb, а не из аналитики. Живёт в подзаголовке,
      // а не отдельными карточками: это справка о том, что вообще может
      // показываться, а не результат периода.
      subtitle: summary
        ? [
            `${num(summary.objects)} в портфолио`,
            `${num(summary.published)} опубликовано`,
            `${num(summary.drafts)} черновиков`,
            summary.ideas ? `${num(summary.ideas)} идей отдельно` : null,
          ]
            .filter(Boolean)
            .join(" · ")
        : null,
      sorts: (
        <PillGroup
          ariaLabel="Сортировка работ"
          options={PROJECT_SORTS}
          value={projectSort}
          onChange={onProjectSort}
        />
      ),
      rows: <ProjectRows items={projects} sort={projectSort} />,
      footer: projects.some((item) => item.ctr !== null && item.ctr < WEAK_CTR)
        ? "Оранжевым отмечены строки, где из ста показов открывают меньше трёх. Обычно дело в том, что видно снаружи: обложка и название."
        : null,
      empty: projects.length ? null : emptyText(projectSort),
      href: "/expert/analytics/projects",
      linkLabel: "Все работы",
    },
    ...(articles.length
      ? [
          {
            value: "articles",
            label: "Статьи",
            title: "Статьи в цифрах",
            hint: hintOf(CONTENT_ARTICLE_SORTS, articleSort),
            subtitle: `${plural(articles.length, "статья", "статьи", "статей")} в кабинете · ${plural(
              articles.reduce((sum, row) => sum + row.reads, 0),
              "чтение",
              "чтения",
              "чтений",
            )} за период`,
            sorts: (
              <PillGroup
                ariaLabel="Сортировка статей"
                options={CONTENT_ARTICLE_SORTS}
                value={articleSort}
                onChange={onArticleSort}
              />
            ),
            rows: (
              <ArticlesTable
                items={articles.slice(0, CONTENT_PREVIEW_LIMIT)}
                hrefBase="/expert/analytics/articles"
                showAuthor={false}
                sort={articleSort}
              />
            ),
            footer:
              "Открытие это ещё не чтение. Чтением считается заход, где текст правда читали: с порогом по времени и скорости.",
            href: "/expert/analytics/articles",
            linkLabel: "Все статьи",
          } satisfies ObjectsTab,
        ]
      : []),
    ...(videos.length
      ? [
          {
            value: "videos",
            label: "Ролики",
            title: "Ролики в цифрах",
            hint: hintOf(CONTENT_VIDEO_SORTS, videoSort),
            subtitle: `${plural(videos.length, "ролик", "ролика", "роликов")} в кабинете · ${plural(
              videos.reduce((sum, row) => sum + row.views, 0),
              "досмотр",
              "досмотра",
              "досмотров",
            )} за период`,
            sorts: (
              <PillGroup
                ariaLabel="Сортировка роликов"
                options={CONTENT_VIDEO_SORTS}
                value={videoSort}
                onChange={onVideoSort}
              />
            ),
            rows: (
              <VideosTable
                items={videos.slice(0, CONTENT_PREVIEW_LIMIT)}
                hrefBase="/expert/analytics/videos"
                showAuthor={false}
                sort={videoSort}
              />
            ),
            footer:
              "Просмотром считается досмотр дольше порога, а не запуск. Поэтому запусков всегда больше.",
            href: "/expert/analytics/videos",
            linkLabel: "Все ролики",
          } satisfies ObjectsTab,
        ]
      : []),
  ];

  // `id` — цель ссылки «Вся аналитика» со страницы работы: возвращаться надо
  // к списку, из которого работу и открыли, а не к началу экрана. Вкладка по
  // умолчанию как раз работы, так что якорь приводит туда же, куда приводил.
  return <ObjectsPanel id="projects" tabs={tabs} />;
}

function hintOf<T extends string>(
  options: readonly { value: T; label: string; hint: string }[],
  value: T,
): string {
  return options.find((option) => option.value === value)?.hint ?? "";
}
