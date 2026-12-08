"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { Card } from "@/components/analytics/Card";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { SortControl } from "@/components/analytics/SortControl";
import { Skeleton, Unavailable } from "@/components/analytics/States";
import { usePhone } from "@/components/cabinet/usePhone";
import {
  ARTICLE_SORTS,
  PERIODS,
  VIDEO_SORTS,
  fetchArticles,
  fetchVideos,
  isServiceDown,
  type ArticleRow,
  type ArticleSort,
  type ContentKind,
  type VideoRow,
  type VideoSort,
} from "@/lib/content-analytics";

import {
  ArticlesTable,
  EmptyState,
  VideosTable,
} from "@/components/analytics/content";

/**
 * Аналитика контента платформы — статьи и ролики на одном экране.
 *
 * Две вкладки, а не два раздела меню: вопрос у них один и тот же — «показали,
 * открыли, и сколько из этого досмотрели/дочитали», — и таблицы отличаются
 * только названиями колонок. Два почти одинаковых экрана разъехались бы ровно
 * так, как в Jinja разъехались две страницы дашборда.
 *
 * **Объект без единого события остаётся в списке.** Полный набор id известен
 * api-server'у (он же уезжает в аналитику), а отчёт возвращает только то, о чём
 * есть данные, — разность и есть «эту статью никто не открывал». Молчание о
 * статье не должно выглядеть как её отсутствие.
 *
 * **Прочерк и ноль — разные вещи, и это видно.** Средняя глубина при нуле
 * чтений приходит `null` и рисуется прочерком: «0%» читалось бы как «дочитывают
 * до нуля», хотя на деле статью просто не открывали.
 */

const DEFAULT_DAYS = 30;

const TABS = [
  { value: "articles" as const, label: "Статьи" },
  { value: "videos" as const, label: "Видео" },
];

export function ContentAnalyticsClient() {
  const phone = usePhone();
  const [kind, setKind] = useState<ContentKind>("articles");
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [articleSort, setArticleSort] = useState<ArticleSort>("views");
  const [videoSort, setVideoSort] = useState<VideoSort>("views");
  const [publishedOnly, setPublishedOnly] = useState(false);

  const [articles, setArticles] = useState<ArticleRow[] | null>(null);
  const [videos, setVideos] = useState<VideoRow[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [down, setDown] = useState(false);
  const [error, setError] = useState("");

  // Гонка ответов: вкладку, период и сортировку переключают быстрее сети, и
  // ответ на прошлый запрос, придя вторым, перезаписал бы текущий.
  const requestId = useRef(0);

  const load = useCallback(async () => {
    const id = (requestId.current += 1);
    setLoading(true);
    setError("");
    try {
      if (kind === "articles") {
        const data = await fetchArticles(days, articleSort, publishedOnly);
        if (id !== requestId.current) return;
        setArticles(data.items);
      } else {
        const data = await fetchVideos(days, videoSort, publishedOnly);
        if (id !== requestId.current) return;
        setVideos(data.items);
      }
      setDown(false);
    } catch (cause) {
      if (id !== requestId.current) return;
      // Недоступность сервиса и ошибка запроса — разные экраны: первую чинит
      // ожидание, вторую нет, и одинаковый текст врал бы в одну из сторон.
      if (isServiceDown(cause)) {
        setDown(true);
      } else {
        setError(cause instanceof Error ? cause.message : "Не удалось загрузить отчёт.");
      }
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [kind, days, articleSort, videoSort, publishedOnly]);

  useEffect(() => {
    void load();
  }, [load]);

  const items = kind === "articles" ? articles : videos;
  const showSkeleton = loading && items === null;

  return (
    <AdminPage
      title="Аналитика контента"
      description="Как показывают, открывают и дочитывают статьи и ролики платформы. Считается по событиям мобильного приложения."
      actions={
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
          <SegmentedControl
            options={PERIODS}
            value={days}
            onChange={setDays}
            ariaLabel="Период"
            stretch
          />
        </div>
      }
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SegmentedControl
          options={TABS}
          value={kind}
          onChange={setKind}
          ariaLabel="Что показывать"
        />

        <label className="flex min-h-10 cursor-pointer items-center gap-2 text-sm text-neutral-text-secondary">
          <input
            type="checkbox"
            checked={publishedOnly}
            onChange={(event) => setPublishedOnly(event.target.checked)}
            className="size-4 rounded border-neutral-border accent-primary"
          />
          Только опубликованные
        </label>
      </div>

      {down ? (
        <Unavailable onRetry={load} />
      ) : showSkeleton ? (
        <Skeleton />
      ) : (
        <Card
          title={kind === "articles" ? "Статьи" : "Ролики"}
          hint={
            kind === "articles"
              ? "«Чтения» — засчитанные сессии, а не открытия: слишком быстрая прокрутка до конца чтением не считается. «Глубина» — какая доля текста прочитана в среднем, «дочитали» — доля от 90% и выше."
              : "«Запуски» — сколько раз включили плеер, «досмотры» — сколько досмотрели. Удержание считается от запусков, а не от показов карточки: показ это увиденная обложка в ленте."
          }
          aside={
            // Семь таблеток на телефоне ложились в четыре ряда; шторка
            // `SortControl` заодно объясняет каждый пункт.
            phone ? (
              <SortControl
                options={kind === "articles" ? ARTICLE_SORTS : VIDEO_SORTS}
                value={kind === "articles" ? articleSort : videoSort}
                onChange={(value) =>
                  kind === "articles"
                    ? setArticleSort(value as ArticleSort)
                    : setVideoSort(value as VideoSort)
                }
                ariaLabel="Сортировка"
              />
            ) : (
              <SegmentedControl
                options={kind === "articles" ? ARTICLE_SORTS : VIDEO_SORTS}
                value={kind === "articles" ? articleSort : videoSort}
                onChange={(value) =>
                  kind === "articles"
                    ? setArticleSort(value as ArticleSort)
                    : setVideoSort(value as VideoSort)
                }
                ariaLabel="Сортировка"
                size="sm"
              />
            )
          }
        >
          {error ? (
            <p className="mt-4 text-sm text-[#c2410c]">{error}</p>
          ) : items && items.length ? (
            // Отступ сверху рисует сама таблица (`TableShell`) — один и тот же
            // на всех экранах, где она стоит.
            kind === "articles" ? (
              <ArticlesTable
                items={articles ?? []}
                hrefBase="/admin/content-analytics/articles"
                sort={articleSort}
              />
            ) : (
              <VideosTable
                items={videos ?? []}
                hrefBase="/admin/content-analytics/videos"
                sort={videoSort}
              />
            )
          ) : (
            <EmptyState
              text={
                publishedOnly
                  ? "Опубликованных материалов нет. Снимите фильтр, чтобы увидеть черновики и скрытое."
                  : kind === "articles"
                    ? "Статей пока нет. Как только они появятся и их начнут показывать в приложении, здесь будут показы, открытия и глубина чтения."
                    : "Роликов пока нет. Как только они появятся в ленте, здесь будут запуски, время просмотра и досматриваемость."
              }
            />
          )}
        </Card>
      )}

      {/* Оговорка своя на каждую вкладку: расхождение со счётчиком карточки
          есть только у статьи — у ролика такого счётчика в `mydb` нет вовсе,
          и общая подпись обещала бы объяснение тому, чего на экране нет. */}
      <p className="text-xs text-neutral-text-secondary">
        {kind === "articles"
          ? "Данные из мобильного приложения. Счётчик просмотров на карточке статьи считает и веб тоже, поэтому он всегда больше здешних открытий."
          : "Данные из мобильного приложения. Веб ролики не считает, поэтому здесь только просмотры из приложения."}
      </p>
    </AdminPage>
  );
}
