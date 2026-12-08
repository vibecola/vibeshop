"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  DEFAULT_DAYS,
  fetchVideo,
  fetchVideoTimeline,
  sourceRows,
  type InitialVideo,
  type VideoAnalyticsResponse,
  type VideoTimelinePoint,
} from "@/lib/analytics";
import { DASH, num, pct, watchTime } from "@/lib/format";
import { Icon } from "@/components/icons";
import { BarList } from "@/components/analytics/BarList";
import { Card } from "@/components/analytics/Card";
import { DetailHeader } from "@/components/analytics/DetailHeader";
import { MetricChart } from "@/components/analytics/MetricChart";
import {
  Skeleton,
  Unavailable,
  useFailureLog,
} from "@/components/analytics/States";
import {
  CompareRow,
  PositionPanel,
  RetentionPanel,
  StatGrid,
} from "@/components/analytics/Stats";
import { useAnalyticsScope } from "@/components/analytics/scope";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Аналитика одного ролика.
 *
 * Три знаменателя, и все три разные: показы карточки → запуски плеера →
 * засчитанные просмотры. Удержание считается от запусков («не обманывает ли
 * обложка»), досмотры до конца — от просмотров («доснимаем ли мы до конца»).
 * Слитые в одно число, они перестают отвечать на оба вопроса сразу.
 */

const CHART_METRICS = [
  { value: "card_impressions" as const, label: "Показы", title: "Показы карточки" },
  { value: "video_impressions" as const, label: "Запуски", title: "Запуски плеера" },
  { value: "views" as const, label: "Просмотры", title: "Засчитанные просмотры" },
  {
    value: "watch_time_ms" as const,
    label: "Время",
    title: "Время просмотра",
    format: watchTime,
  },
];

export function VideoClient({
  companyId,
  videoId,
  initial,
}: {
  companyId: number;
  videoId: number;
  initial: InitialVideo;
}) {
  const { basePath } = useAnalyticsScope();
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [data, setData] = useState<VideoAnalyticsResponse | null>(initial.video);
  const [points, setPoints] = useState<VideoTimelinePoint[]>(
    initial.timeline?.points ?? [],
  );
  const [failed, setFailed] = useState(initial.failed);
  const log = useFailureLog();
  const [busy, setBusy] = useState(false);

  // Первый прогон пропускаем: ровно эти числа уже приехали с сервера.
  const skip = useRef(true);

  const load = useCallback(
    async (nextDays: number) => {
      setBusy(true);
      try {
        const [next, timeline] = await Promise.all([
          fetchVideo(companyId, videoId, nextDays),
          fetchVideoTimeline(companyId, videoId, nextDays),
        ]);
        setData(next);
        setPoints(timeline.points ?? []);
        setFailed(false);
        log.recovered();
      } catch (error) {
        log.failed(error);
        setFailed(true);
      } finally {
        setBusy(false);
      }
    },
    [companyId, videoId, log],
  );

  useEffect(() => {
    if (skip.current) {
      skip.current = false;
      return;
    }
    void load(days);
  }, [days, load]);

  const video = data?.video;
  const totals = data?.totals;

  return (
    <PageColumn>
      <DetailHeader
        backHref={`${basePath}/videos`}
        backLabel="Все ролики"
        title={video?.title ?? `Ролик #${videoId}`}
        subtitle={
          video?.duration_ms !== null && video?.duration_ms !== undefined
            ? watchTime(video.duration_ms)
            : null
        }
        badge={video && !video.is_published ? "не в ленте" : null}
        days={days}
        onDays={setDays}
      />

      {failed ? (
        <Unavailable onRetry={() => load(days)} />
      ) : !data || !totals ? (
        <Skeleton />
      ) : (
        <div
          className={`flex flex-col gap-6 transition-opacity ${
            busy ? "opacity-60" : ""
          }`}
          aria-busy={busy}
        >
          <Card
            title="Путь зрителя"
            hint="Показ значит, что карточку увидели. Запуск значит, что плеер начал играть. Просмотр значит, что ролик досмотрели. Каждый шаг считается от предыдущего."
            aside={
              <div className="text-right">
                <p className="text-[32px] font-bold leading-none text-neutral-text">
                  {pct(totals.retention) ?? DASH}
                </p>
                <p className="mt-1 text-xs text-neutral-text-secondary">
                  досматривают запуски
                </p>
              </div>
            }
          >
            <div className="mt-5">
              <StatGrid
                cells={[
                  {
                    key: "card_impressions",
                    label: "Показы",
                    value: num(totals.card_impressions),
                    hint: "карточка попалась на глаза",
                  },
                  {
                    key: "video_impressions",
                    label: "Запуски",
                    value: num(totals.video_impressions),
                    hint: "плеер начал играть",
                  },
                  {
                    key: "views",
                    label: "Просмотры",
                    value: num(totals.views),
                    hint: "досмотрели дольше порога",
                    tone: "accent",
                  },
                  {
                    key: "completions",
                    label: "До конца",
                    value: num(totals.completions),
                    hint: `${pct(totals.completion_rate) ?? DASH} от просмотров`,
                  },
                ]}
              />
            </div>
          </Card>

          <div className="grid items-start gap-6 lg:grid-cols-[1.35fr_1fr]">
            <MetricChart
              title="По дням"
              hint="Дни считаются по московскому времени."
              days={days}
              points={points}
              metrics={CHART_METRICS}
            />
            <RetentionPanel curve={data.retention_curve} />
          </div>

          <div className="grid items-start gap-6 lg:grid-cols-2">
            <Card
              title="Как это на фоне остальных роликов"
              hint="Средние по вашим роликам за тот же период. Сравнение с «вообще за всё время» врало бы на любой сезонности."
            >
              <div className="mt-4 flex flex-col gap-3">
                <CompareRow
                  label="Досматривают запуски"
                  own={totals.retention}
                  average={data.catalog_average.retention}
                />
                <CompareRow
                  label="Досматривают до конца"
                  own={totals.completion_rate}
                  average={data.catalog_average.completion_rate}
                />
              </div>
              <p className="mt-4 text-[12.5px] leading-relaxed text-neutral-text-secondary">
                Прочерк это не ноль. Проценты не считаются, пока запусков или
                просмотров слишком мало, чтобы они что-то значили.
              </p>
            </Card>

            <PositionPanel position={data.position} />
          </div>

          <Card
            title="Как смотрят"
            hint="Время считается по фактическому проигрыванию, поэтому оно бывает больше длительности ролика. Так выглядят перезапуски."
          >
            <div className="mt-5">
              <StatGrid
                cells={[
                  {
                    key: "watch_time",
                    label: "Всего смотрели",
                    value: watchTime(totals.watch_time_ms),
                  },
                  {
                    key: "avg_watch",
                    label: "В среднем за просмотр",
                    value: totals.views ? watchTime(totals.avg_watch_ms) : DASH,
                    hint: totals.views ? undefined : "просмотров не было",
                    tone: totals.views ? undefined : "muted",
                  },
                  {
                    key: "loops",
                    label: "Перезапуски",
                    value: num(totals.loops),
                    hint: "смотрели по второму кругу",
                  },
                  {
                    key: "sound",
                    label: "Со звуком",
                    value: pct(totals.sound_on_rate) ?? DASH,
                    // Занижено для сборок, которые поле не шлют: «звука не
                    // было» и «не прислали» дают один и тот же ноль, и
                    // умолчать об этом значило бы выдать второе за первое.
                    hint: "старые сборки поле не присылают",
                    tone: totals.sound_on_rate === null ? "muted" : undefined,
                  },
                ]}
              />
            </div>
          </Card>

          <div className="grid items-start gap-6 lg:grid-cols-2">
            <Card
              title="Откуда приходят"
              hint="Места приложения, из которых открывали именно этот ролик."
            >
              <div className="mt-4">
                <BarList
                  rows={sourceRows(data.by_source, "view")}
                  empty="За этот период ролик не смотрели."
                />
              </div>
            </Card>

            <Card
              title="Делятся ли роликом"
              hint="Только нажатия на кнопку. Куда ушла ссылка, мы знать не можем: в событии лежит выбранный пункт системного меню, а не адресат и не факт доставки."
            >
              <div className="mt-4 grid gap-4 sm:grid-cols-2">
                <div className="rounded-lg bg-[#f9fafb] p-4">
                  <p className="text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
                    Нажали «поделиться»
                  </p>
                  <p className="mt-1.5 text-2xl font-bold text-neutral-text">
                    {num(totals.shares)}
                  </p>
                </div>
                <div className="rounded-lg bg-[#f9fafb] p-4">
                  <p className="text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
                    Пришли по ссылке
                  </p>
                  <p className="mt-1.5 text-2xl font-bold text-neutral-text">
                    {num(data.by_source.view?.share ?? 0)}
                  </p>
                  <p className="mt-1 text-xs leading-snug text-neutral-text-secondary">
                    просмотры с источником «по ссылке»
                  </p>
                </div>
              </div>
            </Card>
          </div>

          <div className="flex items-start gap-2.5 rounded-xl border border-neutral-border bg-white px-4 py-3.5">
            <Icon name="mobile" className="shrink-0 text-[20px] text-neutral-text-secondary" />
            <p className="text-[12.5px] leading-relaxed text-neutral-text-secondary">
              {data.data_source_note}. Просмотры на сайте в эти числа не
              попадают: события шлёт только приложение.
            </p>
          </div>
        </div>
      )}
    </PageColumn>
  );
}
