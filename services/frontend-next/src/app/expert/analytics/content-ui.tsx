"use client";

import Link from "next/link";

import { Card } from "@/components/analytics/Card";
import { Icon } from "@/components/icons";
import { pctOrDash } from "@/lib/format";

/**
 * Мелочь раздела «Статьи и ролики» в кабинете специалиста.
 *
 * Таблицы сюда не переписаны: они общие с админским экраном аналитики контента
 * (`components/analytics/content.tsx`), потому что числа в них считает один и
 * тот же сервис. Врезок на сводной здесь тоже больше нет — статьи и ролики
 * стоят там вкладками одной карточки с работами (`ObjectsCard`). Остаётся то,
 * чего у админского экрана нет: «что происходит после открытия» и пустые
 * состояния кабинета.
 *
 * Правило прочерка то же, что на всём экране: доля, которую не из чего
 * посчитать, рисуется прочерком, а не «0%». Ноль значит «никто не дочитал»,
 * прочерк — «чтений не было вовсе».
 */

/* -------------------------------------------------------------------------- */
/* Что происходит после открытия                                              */
/* -------------------------------------------------------------------------- */

type RateRow = {
  label: string;
  /** Доля с сервера. `null` — знаменателя не хватило, и это прочерк, не ноль. */
  value: number | null;
  /** От чего считается. Знаменатели у соседних строк разные, и это надо сказать. */
  base: string;
};

/**
 * Две доли столбиками, каждая со своим знаменателем.
 *
 * Воронки здесь намеренно нет. У воронки каждый шаг считается от предыдущего, а
 * сервер отдаёт готовыми только те доли, у которых знаменатель ему известен:
 * у ролика это «досмотры от запусков» и «до конца от запусков», у статьи —
 * «чтения от открытий» и «дочитали от чтений». Досчитать недостающий шаг на
 * клиенте значило бы выдать за измерение то, чего никто не мерил, поэтому
 * знаменатель написан словами у каждой строки.
 */
export function ContentRatesPanel({
  title,
  hint,
  rows,
  footer,
}: {
  title: string;
  hint: string;
  rows: RateRow[];
  footer?: string;
}) {
  return (
    <Card title={title} hint={hint}>
      <div className="mt-5 flex flex-col gap-4">
        {rows.map((row) => (
          <div key={row.label}>
            <div className="flex items-baseline justify-between gap-3">
              <p className="text-sm font-bold text-neutral-text">{row.label}</p>
              <p className="text-lg font-bold tabular-nums text-neutral-text">
                {pctOrDash(row.value)}
              </p>
            </div>
            <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-[#f0f2f4]">
              {/* Ширина рисуется только у посчитанной доли: полоса нулевой
                  длины рядом с прочерком читалась бы как настоящий ноль. */}
              {row.value === null ? null : (
                <div
                  className="h-full rounded-full bg-primary"
                  style={{ width: `${Math.min(100, Math.round(row.value * 100))}%` }}
                />
              )}
            </div>
            <p className="mt-1 text-xs text-neutral-text-secondary">{row.base}</p>
          </div>
        ))}
      </div>
      {footer ? (
        <p className="mt-4 text-[12.5px] leading-relaxed text-neutral-text-secondary">
          {footer}
        </p>
      ) : null}
    </Card>
  );
}

/* -------------------------------------------------------------------------- */
/* Пустые состояния                                                           */
/* -------------------------------------------------------------------------- */

/**
 * Пусто по двум разным причинам, и текст у них разный.
 *
 * «У вас нет статей» и «за этот период их не открывали» — не одно и то же:
 * в первом случае надо написать статью, во втором подождать или взять период
 * шире. Один текст на оба случая советовал бы половине людей не то.
 */
export function ContentEmpty({
  kind,
  hasObjects,
  onWiden,
  canWiden,
}: {
  kind: "articles" | "videos";
  hasObjects: boolean;
  onWiden: () => void;
  canWiden: boolean;
}) {
  const article = kind === "articles";
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-neutral-border bg-white px-8 py-12 text-center">
      <Icon
        name={article ? "article" : "play_circle"}
        className="text-[44px] text-neutral-text-secondary"
      />
      <h2 className="text-xl font-bold text-neutral-text">
        {hasObjects
          ? "За этот период данных ещё нет"
          : article
            ? "У вас пока нет статей"
            : "У вас пока нет роликов"}
      </h2>
      <p className="max-w-[520px] text-sm leading-relaxed text-neutral-text-secondary">
        {hasObjects
          ? "Числа появятся через день-два после того, как материал начнут показывать в ленте приложения."
          : article
            ? "Статьи пишутся в кабинете, в разделе «Статьи». Как только первую опубликуют, здесь появятся открытия, чтения и глубина."
            : "Ролики загружаются в кабинете, в разделе «Видео». Как только первый опубликуют, здесь появятся запуски, досмотры и время просмотра."}
      </p>
      {hasObjects && canWiden ? (
        <button
          type="button"
          onClick={onWiden}
          className="mt-2 h-10 rounded-lg border-[1.5px] border-neutral-border px-5 text-sm font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text"
        >
          Посмотреть 90 дней
        </button>
      ) : null}
    </div>
  );
}

/** Объекта нет или он не ваш. Сервер отвечает на это одинаково, и правильно. */
export function ContentNotFound({ kind }: { kind: "article" | "video" }) {
  const article = kind === "article";
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-neutral-border bg-white px-8 py-12 text-center">
      <Icon name="search_off" className="text-[44px] text-neutral-text-secondary" />
      <h2 className="text-xl font-bold text-neutral-text">
        {article ? "Статья не найдена" : "Ролик не найден"}
      </h2>
      <p className="max-w-[520px] text-sm leading-relaxed text-neutral-text-secondary">
        {article
          ? "Возможно, её удалили после того, как открыли эту ссылку. Отчёты показываются только по вашим статьям."
          : "Возможно, его удалили после того, как открыли эту ссылку. Отчёты показываются только по вашим роликам."}
      </p>
      <Link
        href={article ? "/expert/analytics/articles" : "/expert/analytics/videos"}
        className="mt-2 flex h-10 items-center rounded-lg border-[1.5px] border-neutral-border px-5 text-sm font-bold text-neutral-text-secondary transition-colors hover:text-neutral-text"
      >
        {article ? "Ко всем статьям" : "Ко всем роликам"}
      </Link>
    </div>
  );
}

/** Строка «показов столько, а открытий столько» под шапкой объекта. */
export function ObjectSubtitle({ parts }: { parts: (string | null)[] }) {
  const visible = parts.filter(Boolean);
  if (!visible.length) return null;
  return (
    <p className="mt-1.5 text-sm text-neutral-text-secondary">
      {visible.join(" · ")}
    </p>
  );
}
