"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  ContentTimelineCard,
  CurvePanel,
  StatTiles,
  StatusPill,
  contentTiles,
  shortTime,
} from "@/components/analytics/content";
import { PERIODS as PERIOD_OPTIONS } from "@/components/analytics/DetailHeader";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { Unavailable, useFailureLog } from "@/components/analytics/States";
import { Icon } from "@/components/icons";
import { contentLabel } from "@/lib/content-analytics";
import { periodLabel, plural } from "@/lib/format";
import {
  DEFAULT_DAYS,
  NotFoundError,
  fetchArticle,
  fetchVideo,
  type ArticleDetailResponse,
  type VideoDetailResponse,
} from "@/lib/expert-analytics";

import {
  ContentNotFound,
  ContentRatesPanel,
  ObjectSubtitle,
} from "./content-ui";
import { DataSourceNote, SectionSkeleton } from "./ui";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Одна статья или один ролик специалиста.
 *
 * Главный блок здесь — кривая: до сих пор специалист видел только «сколько
 * открыли», и статья, которую бросают на первом экране, выглядела в отчёте так
 * же, как та, которую дочитывают. Кривая отвечает «где именно бросают», и
 * ответ виден по наклону.
 *
 * Знаменатели у кривых разные, и это не деталь вёрстки. У ролика она считается
 * от засчитанных просмотров, у статьи — от засчитанных ЧТЕНИЙ: корзины
 * заполняет событие чтения, и делить их на открытия значило бы включить в
 * знаменатель всех, кто закрыл статью сразу. Считает знаменатель сервер, экран
 * его только подписывает.
 *
 * Числа и блоки — те же, что на админском экране аналитики контента, и это
 * намеренно: считает их один сервис api-server, а кабинет отличается только
 * набором объектов. Разъехавшиеся подписи означали бы, что специалист и
 * поддержка смотрят на одно число и называют его по-разному.
 */

export function ContentDetailClient({
  kind,
  id,
}: {
  kind: "article" | "video";
  id: number;
}) {
  const article = kind === "article";

  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [articleData, setArticleData] = useState<ArticleDetailResponse | null>(null);
  const [videoData, setVideoData] = useState<VideoDetailResponse | null>(null);
  const [failed, setFailed] = useState(false);
  const [missing, setMissing] = useState(false);
  const [busy, setBusy] = useState(false);
  const log = useFailureLog();

  const requestId = useRef(0);

  const load = useCallback(async () => {
    const request = ++requestId.current;
    setBusy(true);
    try {
      if (article) {
        const data = await fetchArticle(id, days);
        if (request !== requestId.current) return;
        setArticleData(data);
      } else {
        const data = await fetchVideo(id, days);
        if (request !== requestId.current) return;
        setVideoData(data);
      }
      setFailed(false);
      log.recovered();
    } catch (error) {
      if (request !== requestId.current) return;
      // «Такого материала у вас нет» и «отчёты лежат» — разные экраны. Свести
      // их к одному «не удалось загрузить» значило бы предлагать повторить
      // запрос там, где повторять нечего.
      if (error instanceof NotFoundError) {
        setMissing(true);
      } else {
        log.failed(error);
        setFailed(true);
      }
    } finally {
      if (request === requestId.current) setBusy(false);
    }
  }, [article, id, days, log]);

  useEffect(() => {
    void load();
  }, [load]);

  const data = article ? articleData : videoData;
  const card = article ? articleData?.article : videoData?.video;
  const totals = article ? articleData?.totals : videoData?.totals;

  const title = contentLabel(card?.title ?? null, id);

  return (
    <PageColumn>
      <header className="flex flex-col gap-4">
        <Link
          href={article ? "/expert/analytics/articles" : "/expert/analytics/videos"}
          className="flex w-fit items-center gap-1 text-[13px] font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text"
        >
          <Icon name="chevron_left" className="text-[18px]" />
          {article ? "Все статьи" : "Все ролики"}
        </Link>

        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-2xl font-bold leading-tight tracking-tight text-neutral-text md:text-3xl">
                {title}
              </h1>
              {card ? <StatusPill published={card.is_published} /> : null}
            </div>
            <ObjectSubtitle
              parts={[
                periodLabel(days),
                articleData?.article.reading_minutes
                  ? plural(
                      articleData.article.reading_minutes,
                      "минута чтения",
                      "минуты чтения",
                      "минут чтения",
                    )
                  : null,
                shortTime(videoData?.video.duration_ms),
              ]}
            />
          </div>
          <SegmentedControl
            ariaLabel="Период"
            options={PERIOD_OPTIONS}
            value={days}
            onChange={setDays}
          />
        </div>
      </header>

      {missing ? (
        <ContentNotFound kind={kind} />
      ) : failed ? (
        <Unavailable onRetry={load} />
      ) : !data || !totals ? (
        <SectionSkeleton rows={2} />
      ) : (
        <div
          className={`flex flex-col gap-6 transition-opacity ${busy ? "opacity-60" : ""}`}
          aria-busy={busy}
        >
          <StatTiles cells={contentTiles(kind, totals)} />

          <ContentTimelineCard kind={kind} days={days} points={data.timeline} />

          <div className="grid items-start gap-6 lg:grid-cols-2">
            {article ? (
              <ContentRatesPanel
                title="Что происходит после открытия"
                hint="От чего считается каждая строка, написано под ней. У строк это разное."
                rows={[
                  {
                    label: "Открытие стало чтением",
                    value: articleData!.totals.read_rate,
                    base: "от открытий статьи",
                  },
                  {
                    label: "Дочитали до конца",
                    value: articleData!.totals.completion_rate,
                    base: "от засчитанных чтений",
                  },
                ]}
                footer="Чтением считается заход, где текст правда читали: с порогом по времени и скорости. Быстрая прокрутка до конца чтением не станет."
              />
            ) : (
              <ContentRatesPanel
                title="Что происходит после запуска"
                hint="Обе строки считаются от запусков плеера, а не от показов обложки."
                rows={[
                  {
                    label: "Досмотрели дольше порога",
                    value: videoData!.totals.retention,
                    base: "от запусков плеера",
                  },
                  {
                    label: "Досмотрели до конца",
                    value: videoData!.totals.completion_rate,
                    base: "от запусков плеера",
                  },
                ]}
                footer="Запуск это ещё не просмотр. Если запускают часто, а досматривают редко, смотрите первые секунды: обычно там обещано не то, что дальше."
              />
            )}

            {article ? (
              <CurvePanel
                curve={articleData!.retention_curve}
                title="Дочитываемость"
                baseLabel="засчитанных чтений"
                audience="читателей"
                hint="Где читатели бросают статью. Считаем от засчитанных чтений, а не от открытий: тот, кто закрыл статью сразу, в это число не входит."
                emptyText="За период не набралось засчитанных чтений, поэтому считать проценты не от чего."
              />
            ) : (
              <CurvePanel
                curve={videoData!.retention_curve}
                title="Досматриваемость"
                baseLabel="засчитанных просмотров"
                audience="зрителей"
                hint="Где зрители бросают ролик. Считаем от засчитанных просмотров, одинаково для всех отметок."
                emptyText="За период не набралось засчитанных просмотров, поэтому считать проценты не от чего."
              />
            )}
          </div>

          <DataSourceNote
            note={
              article
                ? `${data.data_source_note}. Счётчик на карточке статьи считает и заходы с сайта, поэтому он всегда больше`
                : data.data_source_note
            }
          />
        </div>
      )}
    </PageColumn>
  );
}
