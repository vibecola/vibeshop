/* eslint-disable @next/next/no-img-element */
"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import {
  findArticles,
  findProducts,
  findProjects,
  type PickerRow,
} from "@/lib/article-picker";
import {
  BLOCK_META,
  plural,
  type ArticleBlock,
  type CardSnapshot,
  type ProductSnapshot,
} from "@/lib/articles";
import type { ArticlesScope } from "@/lib/articles-scope";

import { TextField } from "./fields";

/**
 * Выбор объекта площадки: товар, подборка товаров, проект портфолио, соседняя
 * статья.
 *
 * Содержимое этих блоков не набирают, а находят, поэтому шторка у них одна и
 * та же: поле поиска, список, выбранное сверху. Разница только в источнике и в
 * том, сколько всего можно отметить.
 *
 * В блок уезжает снимок карточки целиком, а не идентификатор: статья обязана
 * рисоваться без похода в каталог. Из-за этого выбранное здесь не «ссылка»,
 * а копия — если товар переименуют, в старой статье останется прежнее имя, и
 * это правильно: статья описывает то, что было на момент написания.
 */

/** Сколько статей можно отметить в «читайте также» — как в старом редакторе. */
const MAX_RELATED = 3;
/** И сколько товаров в подборке: больше четырёх сетка не держит. */
const MAX_PRODUCTS = 4;

type Props = {
  /**
   * Чьим ключом искать и как назвать выдачу. Проекты и статьи ищутся ключом
   * кабинета: у специалиста он сужен своим `specialist_id`, у редакции не
   * сужен ничем. Выбирать ключ здесь значило бы спрашивать, кто открыл экран.
   */
  scope: ArticlesScope;
  block: ArticleBlock | null;
  patch: (blockId: string, data: ArticleBlock["data"]) => void;
  onClose: () => void;
  /** Текущая статья: сама на себя она ссылаться не должна. */
  articleId: number | null;
};

export function PickerSheet({ scope, block, patch, onClose, articleId }: Props) {
  const shown = useRef<ArticleBlock | null>(null);
  if (block) shown.current = block;
  const current = block ?? shown.current;

  return (
    <BottomSheet
      open={block !== null}
      onClose={onClose}
      title={current ? BLOCK_META[current.type].label : ""}
      subtitle={current ? subtitleFor(scope, current) : undefined}
    >
      {current ? (
        <Body
          scope={scope}
          block={current}
          patch={(data) => patch(current.id, data)}
          onDone={onClose}
          articleId={articleId}
        />
      ) : null}
    </BottomSheet>
  );
}

function subtitleFor(scope: ArticlesScope, block: ArticleBlock): string | undefined {
  switch (block.type) {
    case "product":
      return "Карточка встанет в статью со ссылкой в каталог";
    case "productSet":
      return `Отметьте до ${MAX_PRODUCTS} товаров: в статье они встанут сеткой`;
    // Чьё портфолио и чьи статьи видно, решает подпись ключа, поэтому и слова
    // об этом приезжают областью, а не пишутся здесь.
    case "projectRef":
      return scope.projectPickHint;
    case "related":
      return `До ${MAX_RELATED} ${scope.relatedPickNoun}. Черновики в списке не показываются`;
    default:
      return undefined;
  }
}

function Body({
  scope,
  block,
  patch,
  onDone,
  articleId,
}: {
  scope: ArticlesScope;
  block: ArticleBlock;
  patch: (data: ArticleBlock["data"]) => void;
  onDone: () => void;
  articleId: number | null;
}) {
  switch (block.type) {
    case "product":
      return (
        <Search<ProductSnapshot>
          placeholder="Название или магазин"
          load={findProducts}
          onPick={(value) => {
            patch(value);
            onDone();
          }}
        />
      );

    case "projectRef":
      return (
        <Search<CardSnapshot>
          placeholder="Название работы"
          load={(query) => findProjects(scope.searchKey, query)}
          onPick={(value) => {
            patch(value);
            onDone();
          }}
        />
      );

    case "productSet": {
      const data = block.data;
      const picked = data.items;
      return (
        <div className="flex flex-col gap-3">
          <TextField
            label="Заголовок подборки"
            value={data.title}
            onChange={(title) => patch({ ...data, title })}
            placeholder="Что использовано"
          />
          <Chips
            items={picked.map((p) => ({ id: p.id, name: p.name, photo: p.photo }))}
            onRemove={(id) => patch({ ...data, items: picked.filter((p) => p.id !== id) })}
          />
          <Search<ProductSnapshot>
            placeholder="Название или магазин"
            load={findProducts}
            selected={new Set(picked.map((p) => p.id))}
            full={picked.length >= MAX_PRODUCTS}
            onPick={(value) => {
              const already = picked.some((p) => p.id === value.id);
              if (already) patch({ ...data, items: picked.filter((p) => p.id !== value.id) });
              else if (picked.length < MAX_PRODUCTS)
                patch({ ...data, items: [...picked, value] });
            }}
          />
          <DoneCount
            count={picked.length}
            max={MAX_PRODUCTS}
            word={["товар", "товара", "товаров"]}
            onDone={onDone}
          />
        </div>
      );
    }

    case "related": {
      const data = block.data;
      const picked = data.items;
      return (
        <div className="flex flex-col gap-3">
          <TextField
            label="Заголовок блока"
            value={data.title}
            onChange={(title) => patch({ ...data, title })}
            placeholder="Читайте также"
          />
          <Chips
            items={picked.map((a) => ({ id: a.id, name: a.name, photo: a.cover }))}
            onRemove={(id) => patch({ ...data, items: picked.filter((a) => a.id !== id) })}
          />
          <Search<CardSnapshot>
            placeholder="Заголовок статьи"
            load={(query) => findArticles(scope.searchKey, query, articleId)}
            selected={new Set(picked.map((a) => a.id))}
            full={picked.length >= MAX_RELATED}
            onPick={(value) => {
              const already = picked.some((a) => a.id === value.id);
              if (already) patch({ ...data, items: picked.filter((a) => a.id !== value.id) });
              else if (picked.length < MAX_RELATED)
                patch({ ...data, items: [...picked, value] });
            }}
          />
          <DoneCount
            count={picked.length}
            max={MAX_RELATED}
            word={["статья", "статьи", "статей"]}
            onDone={onDone}
          />
        </div>
      );
    }

    default:
      return null;
  }
}

function DoneCount({
  count,
  max,
  word,
  onDone,
}: {
  count: number;
  max: number;
  word: [string, string, string];
  onDone: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onDone}
      className="flex h-12 w-full items-center justify-center rounded-lg bg-primary text-[15px] font-bold text-white transition-colors hover:bg-primary-dark"
    >
      {count
        ? `Готово · ${count} ${plural(count, ...word)} из ${max}`
        : "Готово"}
    </button>
  );
}

function Chips({
  items,
  onRemove,
}: {
  items: { id: string; name: string; photo: string }[];
  onRemove: (id: string) => void;
}) {
  if (!items.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {items.map((item) => (
        <span
          key={item.id}
          className="inline-flex h-9 max-w-full items-center gap-1.5 rounded-full bg-primary/10 pl-2 pr-1 text-xs font-bold text-primary"
        >
          {item.photo ? (
            <img src={item.photo} alt="" className="h-4 w-5 rounded-sm object-cover" />
          ) : null}
          <span className="truncate">{item.name}</span>
          <button
            type="button"
            onClick={() => onRemove(item.id)}
            aria-label={`Убрать: ${item.name}`}
            className="flex size-7 shrink-0 items-center justify-center rounded-full"
          >
            <Icon name="close" className="text-[16px]" />
          </button>
        </span>
      ))}
    </div>
  );
}

/**
 * Поле поиска и выдача под ним.
 *
 * Запрос уходит с паузой в 300 мс и с номером: ответ применяется, только если
 * он последний. Без номера ранний запрос, пришедший позже, перетирал бы выдачу
 * по последнему набранному слову.
 */
function Search<T>({
  placeholder,
  load,
  onPick,
  selected,
  full,
}: {
  placeholder: string;
  load: (query: string) => Promise<PickerRow<T>[]>;
  onPick: (value: T) => void;
  selected?: Set<string>;
  /** Отмечено максимум: остальные строки гасим, чтобы нажатие не било в пустоту. */
  full?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<PickerRow<T>[]>([]);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const requestId = useRef(0);

  useEffect(() => {
    const id = ++requestId.current;
    const timer = setTimeout(async () => {
      try {
        const found = await load(query);
        if (id !== requestId.current) return;
        setRows(found);
        setState("ready");
      } catch {
        if (id !== requestId.current) return;
        setState("error");
      }
    }, 300);
    return () => clearTimeout(timer);
    // `load` пересоздаётся на каждый рендер родителя — в зависимостях он
    // означал бы новый запрос на каждое нажатие клавиши.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query]);

  return (
    <div className="flex flex-col gap-2">
      <label className="flex h-11 items-center gap-2.5 rounded-lg bg-[#f0f2f4] px-3 dark:bg-gray-800">
        <Icon name="search" className="text-xl text-gray-400" />
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={placeholder}
          className="min-w-0 flex-1 border-none bg-transparent p-0 text-[15px] focus:ring-0"
        />
      </label>

      {state === "error" ? (
        <p className="py-6 text-center text-sm text-neutral-text-secondary">
          Поиск сейчас недоступен. Попробуйте позже.
        </p>
      ) : null}

      <div className="-mx-1 max-h-[46vh] overflow-y-auto">
        {rows.map((row) => {
          const on = selected?.has(row.id) ?? false;
          const blocked = full && !on;
          return (
            <button
              key={row.id}
              type="button"
              disabled={blocked}
              onClick={() => onPick(row.value)}
              className={`flex min-h-16 w-full items-center gap-3 border-b border-gray-100 px-1 py-2.5 text-left transition-colors last:border-b-0 dark:border-gray-700 ${
                on ? "bg-primary/5" : ""
              } ${blocked ? "opacity-40" : ""}`}
            >
              {selected ? (
                <Icon
                  name={on ? "check_box" : "check_box_outline_blank"}
                  className={`text-2xl ${on ? "text-primary" : "text-gray-300"}`}
                />
              ) : null}
              {row.photo ? (
                <img
                  src={row.photo}
                  alt=""
                  className="h-11 w-14 shrink-0 rounded-md bg-[#f0f2f4] object-cover"
                />
              ) : (
                <span className="h-11 w-14 shrink-0 rounded-md bg-[#f0f2f4] dark:bg-gray-800" />
              )}
              <span className="min-w-0 flex-1">
                <span className="line-clamp-2 text-sm font-semibold leading-[1.35] text-neutral-text dark:text-white">
                  {row.title}
                </span>
                {row.subtitle ? (
                  <span className="mt-0.5 line-clamp-1 text-xs text-neutral-text-secondary">
                    {row.subtitle}
                  </span>
                ) : null}
              </span>
              {row.right ? (
                <span className="shrink-0 whitespace-nowrap text-sm font-bold text-neutral-text dark:text-white">
                  {row.right}
                </span>
              ) : null}
            </button>
          );
        })}

        {state === "ready" && rows.length === 0 ? (
          <p className="py-6 text-center text-sm text-neutral-text-secondary">
            Ничего не нашлось.
          </p>
        ) : null}
      </div>
    </div>
  );
}
