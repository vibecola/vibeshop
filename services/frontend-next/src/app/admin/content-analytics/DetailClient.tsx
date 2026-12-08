"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { Skeleton, Unavailable } from "@/components/analytics/States";
import { Icon } from "@/components/icons";
import {
  PERIODS,
  authorLabel,
  contentLabel,
  fetchArticle,
  fetchVideo,
  isServiceDown,
  type ArticleDetailResponse,
  type VideoDetailResponse,
} from "@/lib/content-analytics";

import {
  ContentTimelineCard,
  CurvePanel,
  StatTiles,
  StatusPill,
  contentTiles,
} from "@/components/analytics/content";

/**
 * Карточка одного материала — статьи или ролика.
 *
 * Один клиент на обе сущности: различаются они набором чисел и подписями, а
 * каркас (период, шапка, график, кривая) один и тот же. Две копии этого экрана
 * разъехались бы на первой же правке формулировки.
 *
 * Плитки, график по дням и кривая приехали в `components/analytics/content.tsx`:
 * их же рисует раздел «Статьи и ролики» в кабинете специалиста, где числа
 * считает тот же сервис api-server. Здесь остаётся только оболочка админки —
 * шапка, период и разбор ответа.
 *
 * Кривая удержания приходит с посчитанным знаменателем: у ролика это засчитанные
 * просмотры, у статьи — засчитанные ЧТЕНИЯ. Делить корзины статьи на открытия
 * значило бы включить в знаменатель тех, кто закрыл её на первом экране.
 */

const DEFAULT_DAYS = 30;

export function DetailClient({
  kind,
  id,
}: {
  kind: "article" | "video";
  id: number;
}) {
  const [days, setDays] = useState<number>(DEFAULT_DAYS);

  const [article, setArticle] = useState<ArticleDetailResponse | null>(null);
  const [video, setVideo] = useState<VideoDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [down, setDown] = useState(false);
  const [missing, setMissing] = useState(false);
  const [error, setError] = useState("");

  const requestId = useRef(0);

  const load = useCallback(async () => {
    const requested = (requestId.current += 1);
    setLoading(true);
    setError("");
    try {
      if (kind === "article") {
        const data = await fetchArticle(id, days);
        if (requested !== requestId.current) return;
        setArticle(data);
      } else {
        const data = await fetchVideo(id, days);
        if (requested !== requestId.current) return;
        setVideo(data);
      }
      setDown(false);
      setMissing(false);
    } catch (cause) {
      if (requested !== requestId.current) return;
      // 404 — это «объекта нет», и повторять запрос бессмысленно. Показывать
      // на него «сервис недоступен» с автоповтором значило бы предложить
      // подождать того, чего не будет.
      const status = (cause as { status?: number })?.status;
      if (status === 404) {
        setMissing(true);
      } else if (isServiceDown(cause)) {
        setDown(true);
      } else {
        setError(cause instanceof Error ? cause.message : "Не удалось загрузить отчёт.");
      }
    } finally {
      if (requested === requestId.current) setLoading(false);
    }
  }, [kind, id, days]);

  useEffect(() => {
    void load();
  }, [load]);

  const data = kind === "article" ? article : video;

  const title =
    kind === "article"
      ? contentLabel(article?.article.title ?? null, id)
      : contentLabel(video?.video.title ?? null, id);

  const backHref = "/admin/content-analytics";

  return (
    <AdminPage
      title={title}
      breadcrumbs={
        <Link
          href={backHref}
          className="flex min-h-10 w-fit items-center gap-1 text-sm font-bold text-neutral-text-secondary transition-colors hover:text-primary"
        >
          <Icon name="arrow_back" className="text-[18px]" />
          Аналитика контента
        </Link>
      }
      description={
        data ? (
          <span className="flex flex-wrap items-center gap-2">
            <span>
              {kind === "article"
                ? authorLabel(article?.article.author_name ?? null)
                : authorLabel(video?.video.author_name ?? null, video?.video.author_type)}
            </span>
            <StatusPill
              published={
                kind === "article"
                  ? Boolean(article?.article.is_published)
                  : Boolean(video?.video.is_published)
              }
            />
          </span>
        ) : null
      }
      actions={
        <SegmentedControl
          options={PERIODS}
          value={days}
          onChange={setDays}
          ariaLabel="Период"
          stretch
        />
      }
    >
      {missing ? (
        <div className="rounded-xl border border-neutral-border bg-white px-6 py-14 text-center">
          <p className="text-sm text-neutral-text-secondary">
            {kind === "article" ? "Статья не найдена." : "Ролик не найден."} Возможно, его
            удалили после того, как открыли эту ссылку.
          </p>
          <Link
            href={backHref}
            className="mt-4 inline-flex h-10 items-center rounded-lg bg-primary px-5 text-sm font-bold text-white transition-colors hover:bg-primary-dark"
          >
            Вернуться к списку
          </Link>
        </div>
      ) : down ? (
        <Unavailable onRetry={load} />
      ) : loading && !data ? (
        <Skeleton />
      ) : error ? (
        <p className="text-sm text-[#c2410c]">{error}</p>
      ) : data ? (
        <>
          <StatTiles
            cells={contentTiles(kind, kind === "article" ? article?.totals : video?.totals)}
          />

          <ContentTimelineCard
            kind={kind}
            days={days}
            points={data.timeline}
          />

          {kind === "article" ? (
            <CurvePanel
              curve={article!.retention_curve}
              title="Дочитываемость"
              baseLabel="засчитанных чтений"
              audience="читателей"
              hint="Где читатели бросают статью. Знаменатель — засчитанные чтения, а не открытия: тот, кто закрыл статью сразу, в него не входит."
              emptyText="За период не набралось засчитанных чтений, поэтому считать проценты не от чего."
            />
          ) : (
            <CurvePanel
              curve={video!.retention_curve}
              title="Досматриваемость"
              baseLabel="засчитанных просмотров"
              audience="зрителей"
              hint="Где зрители бросают ролик. Считаем от засчитанных просмотров, одинаково для всех отметок."
              emptyText="За период не набралось засчитанных просмотров, поэтому считать проценты не от чего."
            />
          )}
        </>
      ) : null}
    </AdminPage>
  );
}
