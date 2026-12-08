"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { Card } from "@/components/analytics/Card";
import { ArticlesTable, VideosTable } from "@/components/analytics/content";
import { PERIODS as PERIOD_OPTIONS } from "@/components/analytics/DetailHeader";
import { PillGroup, SegmentedControl } from "@/components/analytics/SegmentedControl";
import { Unavailable, useFailureLog } from "@/components/analytics/States";
import { Icon } from "@/components/icons";
import { periodLabel } from "@/lib/format";
import {
  CONTENT_ARTICLE_SORTS,
  CONTENT_VIDEO_SORTS,
  DEFAULT_DAYS,
  fetchArticles,
  fetchVideos,
  type ArticleRow,
  type ArticleSort,
  type VideoContentRow,
  type VideoSort,
} from "@/lib/expert-analytics";

import { ContentEmpty } from "./content-ui";
import { DataSourceNote, SectionSkeleton } from "./ui";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Полный список статей или роликов специалиста с числами.
 *
 * Один клиент на обе сущности: различаются они колонками таблицы и подписями
 * сортировок, а каркас — период, карточка, пустое состояние — один и тот же.
 * Две копии этого экрана разъехались бы на первой же правке формулировки, ровно
 * как это было бы с админской карточкой материала.
 *
 * Поиска здесь нет, в отличие от списка работ, и это не упущение: статей и
 * роликов у специалиста единицы, а не десятки, и весь набор приезжает одним
 * ответом. Строка поиска над списком из пяти строк — лишний элемент.
 *
 * Материал без единого события остаётся в списке с честными нулями: набор id
 * собирает api-server по всему кабинету, а числа приходят только по тем, о ком
 * они есть. Молчание о статье не должно выглядеть как её отсутствие.
 */

export function ContentListClient({ kind }: { kind: "articles" | "videos" }) {
  const article = kind === "articles";

  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [sort, setSort] = useState<ArticleSort | VideoSort>("views");

  const [articles, setArticles] = useState<ArticleRow[] | null>(null);
  const [videos, setVideos] = useState<VideoContentRow[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const log = useFailureLog();

  // Номер запроса: ответ применяется, только если он последний. Быстрый щелчок
  // по периодам иначе легко оставляет на экране числа за другое окно.
  const requestId = useRef(0);

  const load = useCallback(async () => {
    const id = ++requestId.current;
    setBusy(true);
    try {
      if (article) {
        const data = await fetchArticles(days, sort as ArticleSort);
        if (id !== requestId.current) return;
        setArticles(data.items ?? []);
      } else {
        const data = await fetchVideos(days, sort as VideoSort);
        if (id !== requestId.current) return;
        setVideos(data.items ?? []);
      }
      setFailed(false);
      log.recovered();
    } catch (error) {
      if (id !== requestId.current) return;
      log.failed(error);
      setFailed(true);
    } finally {
      if (id === requestId.current) setBusy(false);
    }
  }, [article, days, sort, log]);

  useEffect(() => {
    void load();
  }, [load]);

  const items = article ? articles : videos;
  const sorts = article ? CONTENT_ARTICLE_SORTS : CONTENT_VIDEO_SORTS;
  const hint = sorts.find((option) => option.value === sort)?.hint ?? "";

  // «Событий не было» и «материалов нет» — разные экраны. Отличить их можно
  // прямо здесь: список приходит со всеми объектами кабинета, поэтому пустой
  // массив значит «писать ещё нечего», а полный с нулями — «пока не открывали».
  const empty = items !== null && items.length === 0;
  const silent =
    items !== null &&
    items.length > 0 &&
    items.every((row) => row.card_impressions === 0 && row.views === 0);

  return (
    <PageColumn>
      <header className="flex flex-col gap-4">
        {/* Обычная ссылка, а не history.back(): на список заходят и по прямому
            адресу, и кнопка, которая в этом случае уводит с сайта, ведёт себя
            непредсказуемо. */}
        <Link
          href="/expert/analytics"
          className="flex w-fit items-center gap-1 text-[13px] font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text"
        >
          <Icon name="chevron_left" className="text-[18px]" />
          Вся аналитика
        </Link>

        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold leading-tight tracking-tight text-neutral-text md:text-3xl">
              {article ? "Статьи в цифрах" : "Ролики в цифрах"}
            </h1>
            <p className="mt-1.5 text-sm text-neutral-text-secondary">
              {periodLabel(days)} · дни по московскому времени
            </p>
          </div>
          <SegmentedControl
            ariaLabel="Период"
            options={PERIOD_OPTIONS}
            value={days}
            onChange={setDays}
          />
        </div>
      </header>

      {failed ? (
        <Unavailable onRetry={load} />
      ) : items === null ? (
        <SectionSkeleton rows={1} />
      ) : empty || silent ? (
        <ContentEmpty
          kind={kind}
          hasObjects={!empty}
          onWiden={() => setDays(90)}
          canWiden={days < 90}
        />
      ) : (
        <>
          <Card title={article ? "Все статьи" : "Все ролики"} hint={hint}>
            <div className="mt-4">
              <PillGroup
                ariaLabel={article ? "Сортировка статей" : "Сортировка роликов"}
                options={sorts}
                value={sort}
                onChange={setSort}
              />
            </div>

            <div
              className={`transition-opacity ${busy ? "opacity-60" : ""}`}
              aria-busy={busy}
            >
              {article ? (
                <ArticlesTable
                  items={articles ?? []}
                  hrefBase="/expert/analytics/articles"
                  showAuthor={false}
                  sort={sort}
                />
              ) : (
                <VideosTable
                  items={videos ?? []}
                  hrefBase="/expert/analytics/videos"
                  showAuthor={false}
                  sort={sort}
                />
              )}
            </div>
          </Card>

          <DataSourceNote
            note={
              article
                ? "Считаются открытия и чтения в мобильном приложении"
                : "Считаются запуски и досмотры в мобильном приложении"
            }
          />
        </>
      )}
    </PageColumn>
  );
}
