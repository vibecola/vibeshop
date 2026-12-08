"use client";

import { Icon } from "@/components/icons";
import type { ArticleBlock } from "@/lib/articles";
import { plainText } from "@/lib/article-html";

/**
 * Панель справа от статьи — только на широком экране (`lg:`).
 *
 * Три вещи, которые на компьютере нужны рядом с текстом, а на телефоне живут
 * в шторках: что осталось до публикации (тот же список, что в шторке
 * «Опубликовать», и те же требования сервера), структура по заголовкам — в
 * длинной статье по ней переходят — и памятка быстрого ввода, без которой
 * «/» и «## » никто не найдёт.
 */

type Ready = {
  title: boolean;
  cover: boolean;
  content: boolean;
  author: boolean;
  authorRequired: boolean;
};

type Props = {
  blocks: ArticleBlock[];
  ready: Ready;
  minutes: number;
  onOpenPublish: () => void;
  onJump: (blockId: string) => void;
};

const SHORTCUTS: [string, string][] = [
  ["/", "любой блок"],
  ["##", "раздел"],
  ["###", "подраздел"],
  ["-", "список"],
  ["1.", "нумерованный список"],
  [">", "цитата"],
  ["---", "разделитель"],
];

export function EditorRail({ blocks, ready, minutes, onOpenPublish, onJump }: Props) {
  const checks: [string, boolean][] = [
    ...(ready.authorRequired ? ([["Автор", ready.author]] as [string, boolean][]) : []),
    ["Заголовок", ready.title],
    ["Обложка", ready.cover],
    ["Текст", ready.content],
  ];
  const left = checks.filter(([, done]) => !done).length;
  const outline = blocks.filter(
    (block): block is Extract<ArticleBlock, { type: "header" }> =>
      block.type === "header" && plainText(block.data.text) !== "",
  );

  const card = "rounded-xl border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-[#1a2632]";

  return (
    <aside className="sticky top-[68px] hidden w-[272px] shrink-0 flex-col gap-4 pb-6 lg:flex">
      <section className={card}>
        <h2 className="mb-2.5 text-[15px] font-bold text-neutral-text dark:text-white">Перед публикацией</h2>
        <ul className="flex flex-col gap-2 text-[15px]">
          {checks.map(([label, done]) => (
            <li
              key={label}
              className={`flex items-center gap-2.5 ${done ? "text-neutral-text dark:text-gray-100" : "text-neutral-text-secondary"}`}
            >
              <Icon
                name={done ? "check_circle" : "radio_button_unchecked"}
                className={`text-xl ${done ? "text-green-700 dark:text-green-400" : ""}`}
              />
              {label}
            </li>
          ))}
        </ul>
        <p className="mt-3 text-sm text-neutral-text-secondary">
          {minutes ? `≈ ${minutes} мин чтения` : "Пока нечего читать"}
        </p>
        {left ? (
          <button
            type="button"
            onClick={onOpenPublish}
            className="mt-2 text-sm font-bold text-primary-dark dark:text-primary"
          >
            Что ещё нужно
          </button>
        ) : null}
      </section>

      {outline.length ? (
        <section className={card}>
          <h2 className="mb-1.5 text-[15px] font-bold text-neutral-text dark:text-white">Структура</h2>
          <nav aria-label="Разделы статьи" className="flex flex-col">
            {outline.map((block) => (
              <button
                key={block.id}
                type="button"
                onClick={() => onJump(block.id)}
                className={`min-h-8 truncate text-left text-[15px] text-neutral-text hover:text-primary-dark dark:text-gray-100 ${
                  block.data.level === 3 ? "pl-3 text-sm" : ""
                }`}
              >
                {plainText(block.data.text)}
              </button>
            ))}
          </nav>
        </section>
      ) : null}

      <section className={card}>
        <h2 className="mb-2.5 text-[15px] font-bold text-neutral-text dark:text-white">Печатать быстрее</h2>
        <dl className="grid grid-cols-[44px_1fr] gap-y-1.5 text-sm">
          {SHORTCUTS.map(([key, label]) => (
            <div key={key} className="contents">
              <dt className="font-mono text-neutral-text dark:text-white">{key}</dt>
              <dd className="text-neutral-text-secondary">{label}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-3 text-[13px] leading-snug text-neutral-text-secondary">
          Знак — в начале строки, потом пробел; «/» срабатывает сразу. Вставили текст из Word или Google Docs —
          абзацы, заголовки и списки разойдутся по блокам сами. Блок можно перетащить за ⋮⋮ слева.
        </p>
      </section>
    </aside>
  );
}
