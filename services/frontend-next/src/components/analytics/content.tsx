"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Card } from "@/components/analytics/Card";
import { SegmentedControl } from "@/components/analytics/SegmentedControl";
import { TimelineChart } from "@/components/analytics/TimelineChart";
import { RetentionCurveChart } from "@/components/analytics/RetentionCurveChart";
import { Icon, type IconName } from "@/components/icons";
import { DASH, dayLabel, num, pctOrDash, periodDays, plural, watchTime } from "@/lib/format";
import {
  authorLabel,
  contentLabel,
  readTime,
  type ArticleRow,
  type RetentionCurve,
  type TimelinePoint,
  type VideoRow,
} from "@/lib/content-analytics";

import { MobileObjectList, barShares, type MobileRowData, type Tone } from "./MobileObjectList";

/**
 * Блоки отчёта по статьям и роликам: статусы, таблицы, плитки, кривая.
 *
 * Модуль общий на два экрана — админскую аналитику контента платформы и раздел
 * «Статьи и ролики» в кабинете специалиста. Отличаются они двумя вещами, и обе
 * стали параметрами: куда ведёт ссылка строки (`hrefBase`) и нужна ли подпись
 * автора (`showAuthor`). В кабинете автор один и это сам хозяин экрана —
 * колонка повторяла бы его имя в каждой строке.
 *
 * Второй копии этих таблиц нет намеренно: числа в них считает один сервис
 * api-server, и разъехаться подписям («Чтения», «Досмотры») значило бы называть
 * одно и то же число разными словами в двух местах.
 *
 * Здесь же держится правило нулей, ради которого экран и затевался: доля,
 * которую не из чего посчитать, рисуется прочерком, а не «0%». Ноль значит
 * «никто не дочитал», прочерк — «чтений не было вовсе», и на экране это две
 * разные строки. Все доли приходят с сервера уже как `number | null`, задача
 * вёрстки — не потерять эту разницу (см. `pctOrDash` в lib/format.ts).
 */

/** Значок публикации. Снятое с публикации остаётся в отчёте — см. репозиторий. */
export function StatusPill({ published }: { published: boolean }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold ${
        published ? "bg-[#e8f5ec] text-[#1d7a4f]" : "bg-[#f0f2f4] text-neutral-text-secondary"
      }`}
    >
      <Icon name={published ? "visibility" : "visibility_off"} className="text-[13px]" />
      {published ? "Опубликовано" : "Скрыто"}
    </span>
  );
}

/**
 * Ячейки, строка и каркас таблицы.
 *
 * Экспортируются, потому что тем же набором собрана таблица работ в кабинете
 * специалиста (`app/expert/analytics/ui.tsx`). На сводной все три списка стоят
 * в одной карточке под переключателем, и собранные разной вёрсткой они
 * разъезжались бы отступами прямо на глазах у человека, переключающего вкладку.
 */

/** Числовая ячейка. `null` — прочерк, а не ноль. */
export function Num({ value, muted = false }: { value: number | null; muted?: boolean }) {
  return (
    <td
      className={`whitespace-nowrap px-3 py-3 text-right text-sm tabular-nums ${
        muted ? "text-neutral-text-secondary" : "font-bold text-neutral-text"
      }`}
    >
      {value === null ? DASH : num(value)}
    </td>
  );
}

/**
 * Ячейка доли. Тот же прочерк, та же причина.
 *
 * `weakBelow` подсвечивает слабую долю оранжевым — им таблица работ отмечает
 * «из ста показов открывают меньше трёх». Порог приходит параметром, а не живёт
 * здесь: у статей и роликов такой отметки нет вовсе, и зашитое число обещало бы
 * им чужое правило.
 */
export function Rate({
  value,
  weakBelow,
}: {
  value: number | null;
  weakBelow?: number;
}) {
  const tone =
    value === null
      ? "text-[#9aa7b4]"
      : weakBelow !== undefined && value < weakBelow
        ? "text-[#c2410c]"
        : "text-neutral-text";
  return (
    <td
      className={`whitespace-nowrap px-3 py-3 text-right text-sm font-bold tabular-nums ${tone}`}
    >
      {pctOrDash(value)}
    </td>
  );
}

/** Ячейка времени. Пустое время — прочерк: среднего по нулю чтений не бывает. */
export function Time({ text }: { text: string | null }) {
  return (
    <td className="whitespace-nowrap px-3 py-3 text-right text-sm tabular-nums text-neutral-text">
      {text ?? DASH}
    </td>
  );
}

export function Th({
  children,
  align = "right",
}: {
  children: React.ReactNode;
  align?: "left" | "right";
}) {
  return (
    <th
      scope="col"
      className={`whitespace-nowrap px-3 py-2.5 text-xs font-bold uppercase tracking-[0.04em] text-neutral-text-secondary ${
        align === "left" ? "text-left" : "text-right"
      }`}
    >
      {children}
    </th>
  );
}

/**
 * Каркас таблицы: полоса прокрутки, шапка, тело.
 *
 * Ширина минимума параметром, потому что колонок у списков разное число, а
 * отступы ячеек одни и те же — их задают `Th` и ячейки ниже, и выравнивание
 * между вкладками держится на том, что другого способа нарисовать строку нет.
 */
export function TableShell({
  minWidth = 860,
  head,
  phone,
  children,
}: {
  minWidth?: number;
  head: React.ReactNode;
  /**
   * Что показать на телефоне вместо таблицы. Шесть колонок в 390 точек не
   * помещаются: видно название и край второй колонки, то есть таблица не
   * отвечает ни на один вопрос. С этим слотом таблица остаётся только с
   * `md`, а ниже стоит список «одна строка — одно число»
   * (`MobileObjectList`, как у товаров и роликов компании). Без слота
   * таблица рисуется на любой ширине, как раньше.
   */
  phone?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <>
      {phone ? (
        // Список выходит на края карточки: разделители строк, не доходящие до
        // края, читаются как рамка внутри рамки. Отступы те же, что у `Card`.
        <div className="-mx-5 sm:-mx-6 md:hidden">{phone}</div>
      ) : null}
      <div className={`mt-5 overflow-x-auto ${phone ? "hidden md:block" : ""}`}>
        <table className="w-full border-collapse" style={{ minWidth }}>
          <thead className="border-b border-neutral-border">
            <tr>{head}</tr>
          </thead>
          <tbody>{children}</tbody>
        </table>
      </div>
    </>
  );
}

/* -------------------------------------------------------------------------- */
/* Телефон: какое число в строке становится крупным                            */
/* -------------------------------------------------------------------------- */

/**
 * Поле, которое на телефоне стоит крупно, и его подпись в шапке списка.
 *
 * Выводится из сортировки, а не передаётся отдельно: список отсортирован по
 * одному полю, и крупно должно стоять оно же, иначе порядок строк спорит с
 * числом в них. Ключи сортировок у кабинета специалиста и у админки разные
 * (`lib/expert-analytics` и `lib/content-analytics`), поэтому здесь строка, а
 * неизвестный ключ падает на «открытия» / «досмотры»: это то, что стоит по
 * умолчанию в обоих.
 *
 * Обе «диагностические» сортировки показывают ту же долю, что и прямая:
 * «бросают в начале» — это та же глубина, только снизу вверх.
 */
type ArticleBig = "views" | "card_impressions" | "reads" | "avg_depth" | "completions" | "read_time";
type VideoBig = "views" | "card_impressions" | "video_impressions" | "retention" | "completions" | "watch_time";

export function articleBigOf(sort: string | undefined): { field: ArticleBig; label: string } {
  switch (sort) {
    case "card_impressions":
      return { field: "card_impressions", label: "Показов" };
    case "reads":
      return { field: "reads", label: "Чтений" };
    case "depth":
    case "low_depth":
      return { field: "avg_depth", label: "Глубина" };
    case "completions":
      return { field: "completions", label: "Дочитали" };
    case "read_time":
      return { field: "read_time", label: "Ср. время" };
    default:
      return { field: "views", label: "Открытий" };
  }
}

export function videoBigOf(sort: string | undefined): { field: VideoBig; label: string } {
  switch (sort) {
    case "card_impressions":
      return { field: "card_impressions", label: "Показов" };
    case "video_impressions":
      return { field: "video_impressions", label: "Запусков" };
    case "retention":
    case "low_retention":
      return { field: "retention", label: "Удержание" };
    case "completions":
      return { field: "completions", label: "До конца" };
    case "watch_time":
      return { field: "watch_time", label: "Ср. время" };
    default:
      return { field: "views", label: "Досмотров" };
  }
}

function coverThumb(cover: string | null, icon: IconName): React.ReactNode {
  return cover ? (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={cover} alt="" loading="lazy" className="size-full object-cover" />
  ) : (
    <Icon name={icon} className="text-[22px]" />
  );
}

function nullTone(value: number | null): Tone | undefined {
  return value === null ? "muted" : undefined;
}

function articleMobileRows(items: ArticleRow[], hrefBase: string, sort: string | undefined): {
  rows: MobileRowData[];
  label: string;
} {
  const { field, label } = articleBigOf(sort);
  const counted = field === "views" || field === "card_impressions" || field === "reads" || field === "completions";
  const bars = barShares(
    items.map((row) => (counted ? (row[field as "views" | "card_impressions" | "reads" | "completions"] ?? 0) : 0)),
    counted,
  );
  const rows = items.map((row, index) => {
    const opens = plural(row.views, "открытие", "открытия", "открытий");
    const reads = plural(row.reads, "чтение", "чтения", "чтений");
    const big =
      field === "avg_depth"
        ? pctOrDash(row.avg_depth)
        : field === "read_time"
          ? (readTime(row.avg_read_time_ms) ?? DASH)
          : num(row[field]);
    const sub =
      field === "views"
        ? `${reads} · ${pctOrDash(row.avg_depth)} глубина`
        : field === "card_impressions"
          ? `${opens} · ${reads}`
          : field === "reads"
            ? `${opens} · ${pctOrDash(row.avg_depth)} глубина`
            : `${reads} · ${opens}`;
    return {
      key: row.article_id,
      thumb: coverThumb(row.cover_url, "article"),
      name: contentLabel(row.title, row.article_id),
      sub: row.is_published ? sub : `${sub} · черновик`,
      big,
      bigTone: field === "avg_depth" ? nullTone(row.avg_depth) : undefined,
      bar: bars[index],
      cells: [
        { label: "Показы", value: num(row.card_impressions) },
        { label: "Открытия", value: num(row.views) },
        { label: "Чтения", value: num(row.reads) },
        { label: "Ср. время", value: readTime(row.avg_read_time_ms) ?? DASH },
        { label: "Глубина", value: pctOrDash(row.avg_depth), tone: nullTone(row.avg_depth) },
        { label: "Дочитали", value: num(row.completions) },
      ],
      href: `${hrefBase}/${row.article_id}`,
    };
  });
  return { rows, label };
}

function videoMobileRows(items: VideoRow[], hrefBase: string, sort: string | undefined): {
  rows: MobileRowData[];
  label: string;
} {
  const { field, label } = videoBigOf(sort);
  const counted =
    field === "views" || field === "card_impressions" || field === "video_impressions" || field === "completions";
  const bars = barShares(
    items.map((row) =>
      counted ? row[field as "views" | "card_impressions" | "video_impressions" | "completions"] : 0,
    ),
    counted,
  );
  const rows = items.map((row, index) => {
    const starts = plural(row.video_impressions, "запуск", "запуска", "запусков");
    const views = plural(row.views, "досмотр", "досмотра", "досмотров");
    const big =
      field === "retention"
        ? pctOrDash(row.retention)
        : field === "watch_time"
          ? (shortTime(row.avg_watch_time_ms) ?? DASH)
          : num(row[field]);
    const sub =
      field === "video_impressions"
        ? `${plural(row.card_impressions, "показ", "показа", "показов")} · ${pctOrDash(row.retention)} досматривают`
        : field === "retention"
          ? `${starts} · ${views}`
          : `${starts} · ${pctOrDash(row.retention)} досматривают`;
    return {
      key: row.video_post_id,
      thumb: coverThumb(row.cover_url, "play_circle"),
      name: contentLabel(row.title, row.video_post_id),
      sub: row.is_published ? sub : `${sub} · не в ленте`,
      big,
      bigTone: field === "retention" ? nullTone(row.retention) : undefined,
      bar: bars[index],
      cells: [
        { label: "Показы", value: num(row.card_impressions) },
        { label: "Запуски", value: num(row.video_impressions) },
        { label: "Досмотры", value: num(row.views) },
        { label: "Ср. время", value: shortTime(row.avg_watch_time_ms) ?? DASH },
        { label: "Удержание", value: pctOrDash(row.retention), tone: nullTone(row.retention) },
        { label: "До конца", value: num(row.completions) },
      ],
      href: `${hrefBase}/${row.video_post_id}`,
    };
  });
  return { rows, label };
}

/**
 * Строка таблицы целиком ведёт на карточку объекта.
 *
 * Не `Link` вокруг строки: `<a>` не может быть родителем `<tr>`, и разметка
 * таблицы этого не переживёт — заголовки колонок перестанут относиться к
 * ячейкам. Поэтому переход вешается на саму строку, а ссылка в первой ячейке
 * остаётся: она умеет то, чего обработчик не умеет вовсе — фокус с клавиатуры,
 * «открыть в новой вкладке», «копировать адрес». Одно нажатие по названию не
 * должно сработать дважды, отсюда проверка `closest`.
 *
 * Выделение текста переходом не считается: числа из таблицы копируют, и
 * отпущенная кнопка мыши после протяжки уводила бы с экрана вместе с ними.
 */
export function LinkedRow({ href, children }: { href: string; children: React.ReactNode }) {
  const router = useRouter();

  return (
    <tr
      className="group cursor-pointer border-b border-neutral-border transition-colors last:border-0 hover:bg-[#fafbfc]"
      onMouseEnter={() => router.prefetch(href)}
      onClick={(event) => {
        if ((event.target as Element).closest("a, button")) return;
        if (window.getSelection()?.toString()) return;
        if (event.metaKey || event.ctrlKey || event.shiftKey) {
          window.open(href, "_blank", "noopener");
          return;
        }
        router.push(href);
      }}
    >
      {children}
    </tr>
  );
}

/**
 * Подпись объекта: обложка, название, подстрочник. Одна на все три таблицы.
 *
 * Обложка стоит у каждого списка, а не только у работ: строку списка узнают по
 * картинке раньше, чем по названию, и статья без неё в одной карточке с
 * работами читалась бы как объект другого сорта. Пустое место под картинку
 * остаётся всегда — иначе строки без обложки съезжали бы влево, и колонка
 * названий шла бы лесенкой.
 */
export function TitleCell({
  href,
  cover,
  icon,
  title,
  meta,
}: {
  href: string;
  /** Обложка объекта. `null` — рисуем значок вместо неё. */
  cover: string | null;
  icon: IconName;
  title: string;
  /** Подстрочник: тип и статус у работы, автор и статус у статьи. */
  meta?: React.ReactNode;
}) {
  return (
    <td className="max-w-[340px] px-3 py-3">
      <div className="flex min-w-0 items-center gap-3">
        <div className="flex size-11 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[#f0f2f4]">
          {cover ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={cover} alt="" className="size-full object-cover" />
          ) : (
            <Icon name={icon} className="text-[22px] text-[#9aa7b4]" />
          )}
        </div>
        <div className="min-w-0">
          <Link
            href={href}
            className="block truncate text-sm font-bold text-neutral-text transition-colors group-hover:text-primary hover:text-primary"
          >
            {title}
          </Link>
          {meta ? (
            <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-neutral-text-secondary">
              {meta}
            </div>
          ) : null}
        </div>
      </div>
    </td>
  );
}

export function ArticlesTable({
  items,
  hrefBase,
  showAuthor = true,
  sort,
}: {
  items: ArticleRow[];
  /** Куда ведёт строка: у админки свой раздел, у кабинета свой. */
  hrefBase: string;
  showAuthor?: boolean;
  /**
   * Чем список отсортирован. На широком экране ничего не меняет: там все
   * колонки видны сразу. На телефоне решает, какое число стоит крупно.
   */
  sort?: string;
}) {
  const phone = articleMobileRows(items, hrefBase, sort);
  return (
    <TableShell
      phone={
        <MobileObjectList
          key={sort}
          columnLabel="Статья"
          valueLabel={phone.label}
          rows={phone.rows}
          openLabel="Открыть статью"
        />
      }
      head={
        <>
          <Th align="left">Статья</Th>
          <Th>Показы</Th>
          <Th>Открытия</Th>
          <Th>Чтения</Th>
          <Th>Ср. время</Th>
          <Th>Глубина</Th>
          <Th>Дочитали</Th>
        </>
      }
    >
      {items.map((row) => (
        <LinkedRow key={row.article_id} href={`${hrefBase}/${row.article_id}`}>
          <TitleCell
            href={`${hrefBase}/${row.article_id}`}
            cover={row.cover_url}
            icon="article"
            title={contentLabel(row.title, row.article_id)}
            meta={
              <>
                {showAuthor ? <span>{authorLabel(row.author_name)}</span> : null}
                <StatusPill published={row.is_published} />
              </>
            }
          />
          <Num value={row.card_impressions} muted />
          <Num value={row.views} />
          <Num value={row.reads} />
          <Time text={readTime(row.avg_read_time_ms)} />
          <Rate value={row.avg_depth} />
          <Num value={row.completions} />
        </LinkedRow>
      ))}
    </TableShell>
  );
}

export function VideosTable({
  items,
  hrefBase,
  showAuthor = true,
  sort,
}: {
  items: VideoRow[];
  hrefBase: string;
  showAuthor?: boolean;
  /** Чем список отсортирован — см. тот же проп у `ArticlesTable`. */
  sort?: string;
}) {
  const phone = videoMobileRows(items, hrefBase, sort);
  return (
    <TableShell
      phone={
        <MobileObjectList
          key={sort}
          columnLabel="Ролик"
          valueLabel={phone.label}
          rows={phone.rows}
          openLabel="Открыть ролик"
        />
      }
      head={
        <>
          <Th align="left">Ролик</Th>
          <Th>Показы</Th>
          <Th>Запуски</Th>
          <Th>Досмотры</Th>
          <Th>Ср. время</Th>
          <Th>Удержание</Th>
        </>
      }
    >
      {items.map((row) => (
        <LinkedRow key={row.video_post_id} href={`${hrefBase}/${row.video_post_id}`}>
          <TitleCell
            href={`${hrefBase}/${row.video_post_id}`}
            cover={row.cover_url}
            icon="play_circle"
            title={contentLabel(row.title, row.video_post_id)}
            meta={
              <>
                {showAuthor ? (
                  <span>{authorLabel(row.author_name, row.author_type)}</span>
                ) : null}
                <StatusPill published={row.is_published} />
                {row.status && row.status !== "ready" ? (
                  <span>Статус: {row.status}</span>
                ) : null}
              </>
            }
          />
          <Num value={row.card_impressions} muted />
          <Num value={row.video_impressions} />
          <Num value={row.views} />
          {/* Среднее на запуск бывает секундным, и `watchTime` подписал бы
              его «0 мин» — см. `shortTime`. */}
          <Time text={shortTime(row.avg_watch_time_ms)} />
          <Rate value={row.retention} />
        </LinkedRow>
      ))}
    </TableShell>
  );
}

/**
 * Кривая удержания. Своя обёртка, а не `RetentionPanel` из
 * components/analytics: та зашита под ролики («Досматриваемость», «засчитанных
 * просмотров»), а у статьи и название другое, и знаменатель — чтения. Подписи
 * параметрами, сам график общий.
 */
export function CurvePanel({
  curve,
  title,
  baseLabel,
  audience,
  hint,
  emptyText,
}: {
  curve: RetentionCurve;
  title: string;
  baseLabel: string;
  /** Кого теряют на самом крутом участке: «читателей», «зрителей». */
  audience: string;
  hint: string;
  emptyText: string;
}) {
  if (!curve.base || !curve.points.length) {
    return (
      <Card title={title} hint={hint}>
        <p className="mt-4 text-[13px] leading-relaxed text-neutral-text-secondary">
          {emptyText}
        </p>
      </Card>
    );
  }

  return (
    <Card title={title} hint={hint}>
      <RetentionCurveChart curve={curve} baseLabel={baseLabel} audience={audience} />
    </Card>
  );
}

/** Плитка чисел под заголовком объекта. `null` — прочерк. */
export function StatTiles({
  cells,
}: {
  cells: { label: string; value: string; hint?: string }[];
}) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {cells.map((cell) => (
        <div
          key={cell.label}
          className="rounded-xl border border-neutral-border bg-white p-4"
        >
          <p className="text-xs font-bold uppercase tracking-[0.04em] text-neutral-text-secondary">
            {cell.label}
          </p>
          <p className="mt-2 text-2xl font-bold tabular-nums text-neutral-text">
            {cell.value}
          </p>
          {cell.hint ? (
            <p className="mt-1 text-xs text-neutral-text-secondary">{cell.hint}</p>
          ) : null}
        </div>
      ))}
    </div>
  );
}

/** Пустой экран. Свой, а не `NoData`: тот завязан на контекст кабинета. */
export function EmptyState({ text }: { text: string }) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-neutral-border bg-white px-6 py-14 text-center">
      <Icon name="analytics" className="text-[40px] text-neutral-text-secondary" />
      <p className="max-w-[520px] text-sm leading-relaxed text-neutral-text-secondary">
        {text}
      </p>
    </div>
  );
}


/**
 * Короткое время: длительность ролика и среднее на запуск.
 *
 * Не `watchTime`: тот считает СУММАРНОЕ время просмотра и округляет до минут —
 * для суммы это верно, а восьмисекундное среднее он подписывает «0 мин», и это
 * читается как поломка, а не как «ролик короткий».
 */
export function shortTime(ms: number | null | undefined): string | null {
  if (!ms) return null;
  if (ms < 60_000) return `${Math.max(1, Math.round(ms / 1000))} с`;
  return watchTime(ms);
}

/**
 * Плитка чисел под заголовком объекта: одна на админский экран и на кабинет.
 *
 * Прочерк там, где доли нет: «0%» на нуле чтений означало бы «дочитывают до
 * нуля», а на деле статью не открывали. Счётчик карточки статьи (`views_count`)
 * стоит рядом с открытиями и подписан отдельно: он инкрементится в `mydb` на
 * каждом открытии, включая веб, а события шлёт только приложение. Числа обязаны
 * расходиться, и показать их рядом дешевле, чем объяснять расхождение в
 * поддержке.
 */
export function contentTiles(
  kind: "article" | "video",
  totals: ArticleRow | VideoRow | null | undefined,
): { label: string; value: string; hint?: string }[] {
  if (!totals) return [];
  if (kind === "article") {
    const t = totals as ArticleRow;
    return [
      { label: "Показы карточки", value: num(t.card_impressions), hint: "В ленте и выдаче" },
      {
        label: "Открытия",
        value: num(t.views),
        hint:
          t.views_count !== null
            ? `${t.ctr === null ? "CTR: показов мало" : `CTR ${pctOrDash(t.ctr)}`} · на карточке ${num(t.views_count)} за всё время`
            : t.ctr === null
              ? "CTR: показов мало"
              : `CTR ${pctOrDash(t.ctr)}`,
      },
      {
        label: "Чтения",
        value: num(t.reads),
        hint: `Среднее время ${readTime(t.avg_read_time_ms) ?? DASH}`,
      },
      {
        label: "Дочитали",
        value: num(t.completions),
        hint: `Глубина в среднем ${pctOrDash(t.avg_depth)}`,
      },
    ];
  }
  const t = totals as VideoRow;
  return [
    { label: "Показы карточки", value: num(t.card_impressions), hint: "В ленте и выдаче" },
    { label: "Запуски плеера", value: num(t.video_impressions) },
    {
      label: "Досмотры",
      value: num(t.views),
      hint:
        t.retention === null
          ? "Досмотров от запусков: запусков мало"
          : `${pctOrDash(t.retention)} от запусков плеера`,
    },
    {
      label: "Время просмотра",
      value: watchTime(t.watch_time_ms),
      hint: `В среднем ${shortTime(t.avg_watch_time_ms) ?? DASH}`,
    },
  ];
}


/**
 * График по дням с переключателем метрики. Один на админский экран и кабинет.
 *
 * Строится по дням периода, а не по точкам ответа: ручка отдаёт **только дни с
 * событиями**, и рисуя их подряд, мы получили бы линию, где день без чтений
 * соседствует с днём через неделю, а расстояние между ними на оси — один шаг.
 * Пропуски достраиваются нулями (`periodDays`).
 *
 * Ноль здесь — не нарушение правила «прочерк вместо нуля»: в этот день событий
 * действительно не было. Прочерк ставится там, где нечем посчитать долю, а не
 * там, где счётчик честно нулевой.
 */
type Metric = { key: string; label: string; format?: (value: number) => string };

export const ARTICLE_METRICS: Metric[] = [
  { key: "views", label: "Открытия" },
  { key: "reads", label: "Чтения" },
  { key: "card_impressions", label: "Показы карточки" },
  { key: "read_time_ms", label: "Время чтения", format: (v) => readTime(v) ?? DASH },
];

export const VIDEO_METRICS: Metric[] = [
  { key: "views", label: "Досмотры" },
  { key: "card_impressions", label: "Показы карточки" },
  { key: "watch_time_ms", label: "Время просмотра", format: (v) => watchTime(v) },
  { key: "completions", label: "Досмотры до конца" },
];

export function ContentTimelineCard({
  kind,
  days,
  points,
}: {
  kind: "article" | "video";
  days: number;
  points: TimelinePoint[];
}) {
  const metrics = kind === "article" ? ARTICLE_METRICS : VIDEO_METRICS;
  const [metric, setMetric] = useState<string>(metrics[0].key);
  const active = metrics.find((item) => item.key === metric) ?? metrics[0];

  const byDay = new Map(
    points.map((point) => [point.day, point as unknown as Record<string, unknown>]),
  );
  const labels = periodDays(days);
  const values = labels.map((day) => {
    const point = byDay.get(day);
    return point ? Number(point[active.key] ?? 0) : 0;
  });

  return (
    <Card
      title="По дням"
      hint="День без событий показан нулём: в ответе аналитики его просто нет. Дни считаются по московскому времени."
      aside={
        <SegmentedControl
          options={metrics.map((item) => ({ value: item.key, label: item.label }))}
          value={active.key}
          onChange={setMetric}
          ariaLabel="Что показывать на графике"
          size="sm"
        />
      }
    >
      <div className="mt-5">
        <TimelineChart
          labels={labels.map(dayLabel)}
          values={values}
          title={active.label}
          formatValue={active.format}
        />
      </div>
    </Card>
  );
}
