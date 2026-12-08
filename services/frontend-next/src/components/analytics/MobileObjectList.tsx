"use client";

import Link from "next/link";
import { useState } from "react";

import { Icon } from "@/components/icons";

/**
 * Список объектов аналитики на телефоне: одна строка — одно число.
 *
 * Таблицы этого раздела — шесть числовых колонок в сетке с `min-width: 700px`
 * внутри горизонтальной прокрутки. На 390 точках из них видно название и край
 * второй колонки, то есть на телефоне таблица не отвечает ни на один вопрос.
 * Здесь строка отвечает ровно на тот, который задала сортировка: крупно стоит
 * поле, по которому список отсортирован, а остальные пять чисел лежат на
 * глубину одного нажатия.
 *
 * Подстрочник — не украшение, а ЗНАМЕНАТЕЛЬ большого числа. «22 800» без пары
 * «388 открытий · 1,7% открывают» не значит ничего: показы сами по себе не
 * говорят, хорошо это или плохо.
 *
 * Полоса под строкой рисуется только у счётных метрик (`bar`). У долей она
 * врала бы дважды: на убывающей сортировке процент от максимума в списке — это
 * доля от доли, а на возрастающей («не открывают») первая строка получила бы
 * самую короткую полосу, то есть картинка спорила бы с порядком.
 *
 * Раскрытие, а не переход: страница объекта грузится, и отсортированный список
 * приходится набирать заново. Первое нажатие отвечает на вопрос прямо здесь,
 * второе — «Открыть карточку» — уводит только тогда, когда нужен график.
 * Открыта всегда одна строка: две съедают экран, и список перестаёт быть
 * списком.
 */

/** Цвет числа. `weak` — доля ниже порога, `muted` — считать не от чего. */
export type Tone = "weak" | "muted";

function toneClass(tone: Tone | undefined): string {
  if (tone === "weak") return "text-[#c2410c]";
  if (tone === "muted") return "text-[#9aa7b4]";
  return "text-neutral-text";
}

/** Ячейка раскрытой части: та же подпись, что у колонки широкой таблицы. */
export type MobileCell = { label: string; value: string; tone?: Tone };

export type MobileRowData = {
  key: string | number;
  /** Обложка 48×48: картинка объекта или заглушка со значком. */
  thumb: React.ReactNode;
  name: string;
  /** Знаменатель большого числа, одной строкой. */
  sub: string;
  /** То самое число, по которому список отсортирован. */
  big: string;
  bigTone?: Tone;
  /**
   * Доля от наибольшего числа в списке, 0..1. `null` — полосы нет вовсе:
   * метрика не счётная либо делить не на что.
   */
  bar: number | null;
  /** Ровно шесть — те же числа, что в колонках широкой таблицы. */
  cells: MobileCell[];
  href: string;
};

export function MobileObjectList({
  columnLabel,
  valueLabel,
  rows,
  openLabel,
}: {
  /** Левая подпись шапки: «Товар», «Ролик». */
  columnLabel: string;
  /** Правая подпись шапки — как называется большое число. Из `SortOption.col`. */
  valueLabel: string;
  rows: MobileRowData[];
  /** Подпись кнопки под раскрытой строкой: «Открыть карточку», «Открыть ролик». */
  openLabel: string;
}) {
  const [open, setOpen] = useState<string | number | null>(null);

  // Легенда полосы появляется, только когда полосы на экране правда есть:
  // объяснять оформление, которого не видно, — шум.
  const hasBars = rows.some((row) => row.bar !== null);

  return (
    <div className="mt-4">
      <div className="flex items-center justify-between border-b border-[#f0f2f4] px-4 pb-2 text-[10.5px] font-bold uppercase tracking-[0.06em] text-neutral-text-secondary">
        <span>{columnLabel}</span>
        <span className="flex items-center gap-0.5">
          {valueLabel}
          <Icon name="arrow_downward" className="text-[12px]" />
        </span>
      </div>

      {rows.map((row) => {
        const expanded = row.key === open;
        return (
          <div key={row.key} className="border-b border-[#f0f2f4]">
            <button
              type="button"
              aria-expanded={expanded}
              onClick={() => setOpen(expanded ? null : row.key)}
              className="flex w-full items-center gap-3 px-4 pb-2.5 pt-2.5 text-left transition-transform duration-fast ease-settle active:scale-[0.98]"
            >
              <span className="relative flex size-12 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[#f0f2f4] text-[#9aa7b4]">
                {row.thumb}
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-bold leading-tight text-neutral-text">
                  {row.name}
                </span>
                <span className="mt-0.5 block truncate text-xs leading-tight text-neutral-text-secondary">
                  {row.sub}
                </span>
              </span>
              <span className="flex shrink-0 items-center gap-px">
                <span
                  className={`text-[19px] font-bold tabular-nums tracking-tight ${toneClass(row.bigTone)}`}
                >
                  {row.big}
                </span>
                {/* Кривая та же, что у короба ниже, и это не косметика.
                    Шеврон — указатель на раскрытие, а не самостоятельное
                    движение: на `ease-settle` он уходил вперёд (на 47 мс
                    повёрнут на 60%, короб открыт на 8%) и обещал раскрытие
                    раньше, чем оно происходило. Померено. */}
                <Icon
                  name="keyboard_arrow_down"
                  className={`text-[18px] text-[#9aa7b4] transition-transform duration-base ease-in-out ${
                    expanded ? "rotate-180" : ""
                  }`}
                />
              </span>
            </button>

            {/* Полоса начинается там же, где текст: под обложкой её край
                читался бы как часть картинки. */}
            {row.bar !== null ? (
              <div className="mb-2 ml-[76px] mr-4 h-[3px] overflow-hidden rounded-sm bg-[#f0f2f4]">
                <div
                  className="h-full rounded-sm bg-primary transition-[width] duration-slow ease-settle"
                  // Минимум 1.2%: доля вроде 0,3% рисуется пустотой, и строка
                  // выглядела бы вовсе без полосы, а не с короткой.
                  style={{ width: `${Math.max(row.bar * 100, 1.2)}%` }}
                />
              </div>
            ) : null}

            {/* Раскрытие едет высотой, а не появляется условным рендерингом.
                Шеврон в шапке строки поворачивается за `duration-base`, и,
                пока блок возникал в один кадр, анимированный указатель обещал
                переход, которого нет: это хуже, чем если бы не двигалось
                ничего.

                Высоту меняет строка сетки `0fr` → `1fr`, а не `max-height` с
                угаданным потолком: у строк разное число ячеек, и потолок,
                взятый с запасом, растягивал бы закрытие тем дольше, чем короче
                содержимое. `min-h-0` обязателен — у элемента сетки
                минимальная высота по умолчанию `auto`, и без него `0fr` не
                схлопывается вовсе.

                `ease-in-out`, а не `ease-settle`: по шкале это кривая для
                того, что и приезжает, и уезжает, а высота блока — ровно оно.
                Прозрачность идёт быстрее высоты (`fast` против `base`), чтобы
                на закрытии текст успел погаснуть до того, как схлопнется
                короб, а не обрезался на полуслове.

                `inert` на закрытом обязателен: `0fr` с `overflow-hidden`
                обрезает содержимое, но из порядка обхода Tab и из дерева
                доступности не убирает — ссылка «открыть» осталась бы
                нажимаемой из ниоткуда. */}
            <div
              className={`grid transition-[grid-template-rows] duration-base ease-in-out ${
                expanded ? "grid-rows-[1fr]" : "grid-rows-[0fr]"
              }`}
            >
              <div className="min-h-0 overflow-hidden">
                <div
                  inert={!expanded}
                  className={`pb-3.5 pl-[76px] pr-4 transition-opacity duration-fast ease-out ${
                    expanded ? "opacity-100" : "opacity-0"
                  }`}
                >
                  {/* Ячейки не переносятся: длинная подпись или цена, свалившись
                      на вторую строку, ломает выравнивание всей сетки 3×2, а не
                      только своей ячейки. */}
                  <div className="grid grid-cols-3 gap-x-2 gap-y-3">
                    {row.cells.map((cell) => (
                      <div key={cell.label} className="min-w-0">
                        <p className="truncate text-[10px] font-bold uppercase tracking-[0.05em] text-neutral-text-secondary">
                          {cell.label}
                        </p>
                        <p
                          className={`mt-0.5 truncate text-[15px] font-bold tabular-nums tracking-tight ${toneClass(cell.tone)}`}
                        >
                          {cell.value}
                        </p>
                      </div>
                    ))}
                  </div>

                  <Link
                    href={row.href}
                    className="mt-3 flex h-10 items-center justify-center gap-1 rounded-[10px] border-[1.5px] border-neutral-border text-[13px] font-bold text-neutral-text-secondary transition-transform duration-fast ease-settle active:scale-[0.98]"
                  >
                    {openLabel}
                    <Icon name="chevron_right" className="text-[17px]" />
                  </Link>
                </div>
              </div>
            </div>
          </div>
        );
      })}

      {hasBars ? (
        <p className="px-4 pt-2.5 text-[11.5px] leading-relaxed text-neutral-text-secondary">
          Полоса под строкой — доля от наибольшего числа в списке.
        </p>
      ) : null}
    </div>
  );
}

/**
 * Доли от наибольшего значения в списке — или пусто, если полосы не рисуются.
 *
 * Здесь, а не в каждой таблице: максимум считается по тому же набору строк,
 * который показан, и посчитанный по-своему в двух местах он дал бы двум
 * спискам разную длину полос при одинаковых числах.
 */
export function barShares(
  values: number[],
  enabled: boolean,
): (number | null)[] {
  if (!enabled) return values.map(() => null);
  const max = Math.max(...values, 0);
  if (max <= 0) return values.map(() => null);
  return values.map((value) => value / max);
}
