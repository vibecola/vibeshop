"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  DEFAULT_DAYS,
  INITIAL_VIDEO_SORT,
  VIDEO_SORTS,
  fetchVideos,
  type VideoRow,
  type VideoSort,
} from "@/lib/analytics";
import { Card } from "@/components/analytics/Card";
import { DetailHeader } from "@/components/analytics/DetailHeader";
import { SortControl } from "@/components/analytics/SortControl";
import { StickyBar } from "@/components/analytics/StickyBar";
import { Unavailable, useFailureLog } from "@/components/analytics/States";
import { VideosTable } from "@/components/analytics/VideosTable";
import { useAnalyticsScope } from "@/components/analytics/scope";
import { PageColumn } from "@/components/cabinet/PageColumn";

/**
 * Все ролики компании с числами.
 *
 * Отдельной страницей, а не длинной таблицей на сводной: сводная отвечает «как
 * дела вообще», и список из полусотни роликов посреди неё этот ответ ломает.
 *
 * Сортировок шесть, и «просмотры» с «запусками» — это два разных вопроса:
 * просмотр у видео означает досмотр дольше порога, а запуск — что плеер начал
 * играть. Ролик может собирать запуски и не собирать просмотров, и именно это
 * различие делает список полезнее топа.
 */
export function VideosClient({
  companyId,
  initial,
}: {
  companyId: number;
  initial: { items: VideoRow[]; failed: boolean };
}) {
  const { basePath } = useAnalyticsScope();
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [sort, setSort] = useState<VideoSort>(INITIAL_VIDEO_SORT);
  const [items, setItems] = useState<VideoRow[]>(initial.items);
  const [failed, setFailed] = useState(initial.failed);
  const log = useFailureLog();
  const [busy, setBusy] = useState(false);

  // Первый прогон пропускаем: ровно этот список уже приехал с сервера.
  const skip = useRef(true);

  const load = useCallback(
    async (nextDays: number, nextSort: VideoSort) => {
      setBusy(true);
      try {
        const data = await fetchVideos(companyId, nextDays, nextSort);
        setItems(data.items ?? []);
        setFailed(false);
        log.recovered();
      } catch (error) {
        log.failed(error);
        setFailed(true);
      } finally {
        setBusy(false);
      }
    },
    [companyId, log],
  );

  useEffect(() => {
    if (skip.current) {
      skip.current = false;
      return;
    }
    void load(days, sort);
  }, [days, sort, load]);

  const hint = VIDEO_SORTS.find((option) => option.value === sort)?.hint ?? "";

  const sortControl = (
    <SortControl
      ariaLabel="Сортировка роликов"
      options={VIDEO_SORTS}
      value={sort}
      onChange={setSort}
    />
  );

  return (
    <PageColumn>
      <DetailHeader
        backHref={basePath}
        backLabel="Вся аналитика"
        title="Ролики в цифрах"
        days={days}
        onDays={setDays}
      />

      {failed ? (
        <Unavailable onRetry={() => load(days, sort)} />
      ) : (
        <>
          {/* На телефоне сортировка липнет к верху: список роликов длинный, и
              уехав вверх вместе с карточкой, она заставляла бы возвращаться к
              его началу ради смены вопроса. */}
          <StickyBar>
            <div className="w-full">{sortControl}</div>
          </StickyBar>

          <Card>
            <h2 className="hidden text-lg font-bold text-neutral-text md:block">
              Все ролики
            </h2>
            <p className="mt-1.5 max-w-hint text-[13px] leading-relaxed text-neutral-text-secondary">
              {hint}
            </p>

            <div className="mt-4 hidden md:block">{sortControl}</div>

            <div
              className={`transition-opacity ${busy ? "opacity-60" : ""}`}
              aria-busy={busy}
            >
              <VideosTable items={items} sort={sort} />
            </div>

            <p className="mt-4 text-[12.5px] leading-relaxed text-neutral-text-secondary">
              Досмотры считаются от запусков плеера, а не от показов карточки.
              Это разные числа, складывать их между собой нельзя.
            </p>
          </Card>
        </>
      )}
    </PageColumn>
  );
}
