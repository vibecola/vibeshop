"use client";

import Link from "next/link";
import { useState } from "react";

import { Icon } from "@/components/icons";

import { Card } from "./Card";
import { SegmentedControl } from "./SegmentedControl";

/**
 * Списки объектов кабинета — одна карточка с переключателем.
 *
 * У специалиста это работы, статьи и ролики, у компании — товары и ролики.
 * Раньше на обоих экранах это были отдельные блоки подряд, и они расходились
 * тремя способами сразу: у одного списка была обложка, у другого нет; кнопка
 * «Все …» у одного стояла в шапке, у другого в подвале; таблицы были собраны
 * разной вёрсткой, и название в одной начиналось левее, чем в соседней.
 * Вкладки закрывают все три расхождения по построению: шапка, отступы и кнопка
 * теперь одни, а не три похожих.
 *
 * Второй довод — длина экрана. Списки подряд занимали по экрану прокрутки
 * каждый на сводной, где список это врезка, а не сам отчёт: подробности живут
 * на отдельной странице раздела, и попасть туда можно кнопкой из шапки.
 *
 * Каркас общий на оба кабинета намеренно. Наполнение у них разное до самых
 * типов строк — у товара корзина, у работы избранное, у ролика досмотры, — но
 * шапка, подсказка, место переключателя сортировки и кнопка «Все …» одни и те
 * же, и вторая копия этой рамки разъехалась бы с первой на первой же правке
 * отступа.
 */

export type ObjectsTab = {
  /** Значение вкладки, оно же ключ списка. */
  value: string;
  /** Подпись на переключателе: «Работы», «Товары», «Ролики». */
  label: string;
  /** Заголовок карточки на этой вкладке. */
  title: string;
  /** Что показывает выбранная сортировка. Меняется вместе с ней. */
  hint: string;
  /**
   * Справка о наборе: сколько всего в каталоге, сколько опубликовано. Это факт
   * из mydb, а не результат периода, поэтому мелким шрифтом под подсказкой, а
   * не плиткой.
   */
  subtitle?: string | null;
  /**
   * Переключатель сортировки — свой у каждого списка. Пусто, когда сортировать
   * нечего: у вкладки без единого объекта таблетки предлагали бы перебирать
   * порядок пустоты.
   */
  sorts?: React.ReactNode;
  /** Сама таблица; сюда же уходят плитки итогов, если у списка они есть. */
  rows: React.ReactNode;
  /** Оговорка под таблицей: что значит подсветка, что считается просмотром. */
  footer?: React.ReactNode;
  /** Текст вместо строк. `null` или пусто — строки есть. */
  empty?: string | null;
  /**
   * Куда ведёт кнопка «Все …». Пусто — кнопки нет: списка, который она открыла
   * бы, пока не существует, и живая кнопка на пустой раздел это обещание, а не
   * выход.
   */
  href?: string;
  linkLabel?: string;
};

export function ObjectsPanel({
  tabs,
  id,
  className = "",
}: {
  tabs: ObjectsTab[];
  /** Якорь для ссылок вида `/analytics#products` — см. вызывающие экраны. */
  id?: string;
  className?: string;
}) {
  const [tab, setTab] = useState<string>(tabs[0]?.value ?? "");

  // Выбранная вкладка может исчезнуть под руками: период сменился, роликов в
  // ответе не осталось. Держать её выбранной значило бы показывать пустоту под
  // переключателем, в котором этой кнопки уже нет.
  const view = tabs.find((item) => item.value === tab) ?? tabs[0];
  if (!view) return null;

  const switcher =
    tabs.length > 1 ? (
      <SegmentedControl
        ariaLabel="Что показывать"
        options={tabs.map(({ value, label }) => ({ value, label }))}
        value={view.value}
        onChange={setTab}
        size="sm"
        stretch
      />
    ) : null;

  return (
    <Card
      id={id}
      className={`scroll-mt-20 md:scroll-mt-6 ${className}`}
    >
      {/* Шапка карточке не отдана, а нарисована здесь, и по двум причинам.
          Первая: на телефоне заголовка нет вовсе — «Товары в цифрах» над
          вкладкой «Товары» это одно и то же слово дважды на экране, где каждая
          строка на счету, и вкладки там сами и есть заголовок. Вторая:
          подсказка стоит ниже кнопок, а не рядом с ними — длина у неё своя на
          каждой вкладке и на каждой сортировке, и в переносящейся шапке
          длинная роликовая подсказка утаскивала переключатель с кнопкой под
          себя целой строкой. */}
      <div className="hidden flex-wrap items-start justify-between gap-4 md:flex">
        <h2 className="min-w-0 text-lg font-bold text-neutral-text">
          {view.title}
        </h2>
        <div className="flex shrink-0 flex-wrap items-center gap-3">
          {switcher}
          {/* Ширина у кнопки фиксированная: «Все товары», «Все работы» и «Все
              ролики» набираются по-разному на несколько пикселей, а группа
              прижата вправо — значит переключатель слева от неё дёргался бы на
              эту разницу при каждом переключении вкладки. */}
          {view.href ? (
            <Link
              href={view.href}
              className="flex h-10 min-w-[140px] items-center justify-center gap-1.5 rounded-lg border-[1.5px] border-neutral-border px-4 text-[13px] font-bold text-neutral-text-secondary transition-colors hover:border-primary/40 hover:text-neutral-text"
            >
              {view.linkLabel}
              <Icon name="chevron_right" className="text-[18px]" />
            </Link>
          ) : null}
        </div>
      </div>

      {/* Телефон: вкладки во всю ширину и без заголовка над ними. */}
      <div className="md:hidden">{switcher}</div>

      {/* Подсказка и сортировка меняются местами на телефоне: там подсказка
          объясняет выбранную сортировку, а объяснение читают под тем, что
          объясняют. На широком экране порядок прежний — подсказка идёт от
          заголовка, а таблетки стоят прямо над таблицей, которую
          переупорядочивают. Один блок с `order`, а не два набора разметки:
          вторая копия разъехалась бы с первой на первой же правке текста. */}
      <div className="flex flex-col">
        {/* Те же размеры, что у `hint` в шапке карточки: место у подсказки
            прежнее, изменилось только то, что она больше не толкает кнопки. */}
        <p className="order-2 mt-2.5 max-w-hint text-[13px] leading-relaxed text-neutral-text-secondary md:order-1 md:mt-1.5">
          {view.hint}
        </p>

        {view.subtitle ? (
          <p className="order-3 mt-1 text-[12.5px] text-[#9aa7b4] md:order-2">
            {view.subtitle}
          </p>
        ) : null}

        {view.sorts ? (
          <div className="order-1 mt-2.5 md:order-3 md:mt-4">{view.sorts}</div>
        ) : null}
      </div>

      {view.rows}

      {view.footer ? (
        <p className="mt-3 text-[12.5px] leading-relaxed text-neutral-text-secondary">
          {view.footer}
        </p>
      ) : null}

      {view.empty ? (
        <p className="mt-5 text-center text-[13.5px] leading-relaxed text-neutral-text-secondary">
          {view.empty}
        </p>
      ) : null}

      {/* Телефон: «Все …» кнопкой во всю ширину под списком. В шапке она
          отняла бы у вкладок половину строки, а её место — в конце списка,
          где человек и упирается в «показано пять из ста». */}
      {view.href ? (
        <Link
          href={view.href}
          className="mt-3.5 flex h-11 items-center justify-center gap-1 rounded-[10px] border-[1.5px] border-neutral-border text-[13.5px] font-bold text-neutral-text-secondary md:hidden"
        >
          {view.linkLabel}
          <Icon name="chevron_right" className="text-[17px]" />
        </Link>
      ) : null}
    </Card>
  );
}
