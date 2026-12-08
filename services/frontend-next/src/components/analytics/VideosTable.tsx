"use client";

import Link from "next/link";
import { Icon } from "@/components/icons";
import {
  INITIAL_VIDEO_SORT,
  VIDEO_SORTS,
  WEAK_RETENTION,
  type VideoRow,
  type VideoSort,
} from "@/lib/analytics";
import { DASH, clipLength, num, pct, pctOrDash, plural, watchTime } from "@/lib/format";
import {
  MobileObjectList,
  barShares,
  type MobileRowData,
  type Tone,
} from "./MobileObjectList";
import { useAnalyticsScope } from "./scope";

/**
 * Список роликов с числами — один и тот же на сводной (врезкой) и на странице
 * «Видео» (целиком).
 *
 * `views` у видео — ДОСМОТРЫ дольше порога, а не открытия карточки, поэтому
 * удержание считается от запусков плеера, а не от показов. Слитые в одно число,
 * они перестали бы отвечать на вопрос, почему показанный ролик не смотрят.
 *
 * На телефоне вместо таблицы — раскрывающиеся строки, как у товаров: шесть
 * колонок туда не помещаются, и крупно стоит то число, по которому список
 * отсортирован.
 */

const GRID =
  "grid grid-cols-[minmax(180px,1fr)_84px_84px_84px_96px_104px] items-center gap-x-3";

function rateTone(value: number | null): Tone | undefined {
  if (value === null) return "muted";
  return value < WEAK_RETENTION ? "weak" : undefined;
}

/** Какое поле становится большим числом строки на телефоне. */
const BIG: Record<
  VideoSort,
  "views" | "video_impressions" | "retention" | "watch_time_ms"
> = {
  views: "views",
  video_impressions: "video_impressions",
  retention: "retention",
  watch_time_ms: "watch_time_ms",
};

const starts = (item: VideoRow) =>
  plural(item.video_impressions, "запуск", "запуска", "запусков");

/** Подстрочник — знаменатель большого числа. */
function subline(item: VideoRow, big: string): string {
  if (big === "video_impressions") {
    return `${plural(item.card_impressions, "показ", "показа", "показов")} · ${pctOrDash(item.retention)} досматривают`;
  }
  if (big === "retention") {
    return `${starts(item)} · ${plural(item.views, "просмотр", "просмотра", "просмотров")}`;
  }
  return `${starts(item)} · ${pctOrDash(item.retention)} досматривают`;
}

export function VideosTable({
  items,
  sort = INITIAL_VIDEO_SORT,
}: {
  items: VideoRow[];
  /** Чем список отсортирован — см. тот же проп у `ProductRows`. */
  sort?: VideoSort;
}) {
  const { basePath } = useAnalyticsScope();

  if (!items.length) {
    return (
      <p className="mt-5 text-center text-[13.5px] leading-relaxed text-neutral-text-secondary">
        За этот период ролики не показывались. Числа появляются через день-два
        после публикации.
      </p>
    );
  }

  const big = BIG[sort];
  const bars = barShares(
    items.map((item) =>
      big === "video_impressions"
        ? item.video_impressions
        : big === "watch_time_ms"
          ? item.watch_time_ms
          : item.views,
    ),
    big !== "retention",
  );

  const mobileRows: MobileRowData[] = items.map((item, index) => ({
    key: item.video_post_id,
    thumb: (
      <>
        {item.cover_url ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={item.cover_url} alt="" className="size-full object-cover" />
        ) : (
          <Icon name="movie" className="text-[22px]" />
        )}
        {/* Ролик может копить показы и уже быть снят с ленты — без этой
            пометки его числа читались бы как текущие. Значок на обложке, а не
            хвост подстрочника: подстрочник обрезается многоточием, и пометка
            пропадала бы первой — то есть ровно у тех роликов, у которых
            длинное название. */}
        {item.is_published ? null : (
          <span className="absolute bottom-0.5 right-0.5 flex size-4 items-center justify-center rounded-full bg-neutral-text/75 text-white">
            <Icon name="visibility_off" className="text-[10px]" title="Не в ленте" />
          </span>
        )}
      </>
    ),
    name: item.title ?? `Ролик #${item.video_post_id}`,
    sub: subline(item, big),
    big:
      big === "retention"
        ? pctOrDash(item.retention)
        : big === "watch_time_ms"
          ? watchTime(item.watch_time_ms)
          : num(big === "video_impressions" ? item.video_impressions : item.views),
    bigTone: big === "retention" ? rateTone(item.retention) : undefined,
    bar: bars[index],
    cells: [
      { label: "Показы", value: num(item.card_impressions) },
      { label: "Запуски", value: num(item.video_impressions) },
      { label: "Просмотры", value: num(item.views) },
      {
        label: "Досматривают",
        value: pctOrDash(item.retention),
        tone: rateTone(item.retention),
      },
      { label: "Времени", value: watchTime(item.watch_time_ms) },
      { label: "Длина", value: clipLength(item.duration_ms) },
    ],
    href: `${basePath}/videos/${item.video_post_id}`,
  }));

  return (
    <>
      <div className="-mx-5 sm:-mx-6 md:hidden">
        <MobileObjectList
          // Раскрытая строка закрывается при смене сортировки: список
          // пересобирается в другом порядке, и оставленная открытой строка
          // оказывалась бы раскрыта где-то в его середине без причины.
          key={sort}
          columnLabel="Ролик"
          valueLabel={
            VIDEO_SORTS.find((option) => option.value === sort)?.col ??
            "Просмотров"
          }
          rows={mobileRows}
          openLabel="Открыть ролик"
        />
      </div>

      <div className="mt-5 hidden overflow-x-auto md:block">
        <div className="min-w-[700px]">
          <div
            className={`${GRID} border-b border-[#f0f2f4] px-2 pb-2.5 text-xs font-bold uppercase tracking-[0.05em] text-neutral-text-secondary`}
          >
            <span>Ролик</span>
            <span className="text-right">Показы</span>
            <span className="text-right">Запуски</span>
            <span className="text-right">Просмотры</span>
            <span className="text-right">Досматривают</span>
            <span className="text-right">Времени</span>
          </div>

          <div className="flex flex-col">
            {items.map((item) => (
              <Link
                key={item.video_post_id}
                href={`${basePath}/videos/${item.video_post_id}`}
                className={`${GRID} rounded-lg border-b border-[#f6f7f8] px-2 py-3 transition-colors hover:bg-[#f9fafb]`}
              >
                <div className="flex min-w-0 items-center gap-3">
                  <div className="flex h-11 w-[38px] shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[#f0f2f4]">
                    {item.cover_url ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={item.cover_url}
                        alt=""
                        className="size-full object-cover"
                      />
                    ) : (
                      <Icon name="movie" className="text-[20px] text-[#9aa7b4]" />
                    )}
                  </div>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-bold text-neutral-text">
                      {item.title ?? `Ролик #${item.video_post_id}`}
                    </p>
                    <p className="mt-0.5 truncate text-xs text-neutral-text-secondary">
                      {[
                        item.duration_ms !== null
                          ? watchTime(item.duration_ms)
                          : null,
                        item.is_published ? null : "не в ленте",
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  </div>
                </div>
                <span className="text-right text-sm text-neutral-text">
                  {num(item.card_impressions)}
                </span>
                <span className="text-right text-sm text-neutral-text">
                  {num(item.video_impressions)}
                </span>
                <span className="text-right text-sm text-neutral-text">
                  {num(item.views)}
                </span>
                <span
                  className={`text-right text-sm font-bold ${
                    item.retention === null
                      ? "text-[#9aa7b4]"
                      : item.retention < WEAK_RETENTION
                        ? "text-[#c2410c]"
                        : "text-neutral-text"
                  }`}
                >
                  {pct(item.retention) ?? DASH}
                </span>
                <span className="text-right text-sm text-neutral-text">
                  {watchTime(item.watch_time_ms)}
                </span>
              </Link>
            ))}
          </div>
        </div>
      </div>
    </>
  );
}
