/* eslint-disable @next/next/no-img-element */
"use client";

import { useRef, type ReactNode } from "react";

import { ArticleBlockView } from "@/components/articles/ArticleBlocks";
import { Icon } from "@/components/icons";
import { BLOCK_META, type ArticleBlock, type BlockData } from "@/lib/articles";
import { plainText } from "@/lib/article-html";

import { RichText } from "./RichText";

/**
 * Блок в редакторе: как его увидит читатель плюс ручка и выделение.
 *
 * Блоки с текстом правятся прямо здесь — это и есть смысл «как увидит
 * читатель»: набирают в том же кегле и с теми же отступами, в каких статья
 * выйдет. У фото подпись и автор тоже правятся по месту; остальное
 * показывается готовым видом и открывает форму вторым нажатием.
 *
 * Действия с блоком не встают под ним. Раньше выбранный блок получал снизу
 * 56 точек под панель «Выше · Ниже · Удалить», и каждое касание сдвигало
 * текст вниз. Теперь на компьютере у блока ручка в поле слева (меню и
 * перетаскивание), а на телефоне действия живут в нижней панели редактора.
 *
 * Нажатие по готовому виду выделяет, а не проваливается по ссылке: внутри
 * карточки товара и «читайте также» есть настоящие ссылки, и в редакторе они
 * увели бы автора со страницы посреди набора. Поэтому готовый вид накрыт
 * слоем, перехватывающим нажатие.
 */

type Props = {
  block: ArticleBlock;
  selected: boolean;
  /** Каретку сюда сразу после появления блока. */
  autoFocus: false | "start" | "end";
  placeholder: string;
  onSelect: () => void;
  patch: (data: ArticleBlock["data"]) => void;
  /** Enter в абзаце или заголовке: до каретки остаётся, после — новый абзац. */
  onSplit: (head: string, tail: string) => void;
  /** Enter на пустом последнем пункте: выйти из списка в абзац. */
  onExitList: (items: BlockData["list"]["items"] | BlockData["checklist"]["items"]) => void;
  /** Backspace в пустом блоке: убрать молча и вернуться к предыдущему. */
  onRemoveEmpty: () => void;
  /** Backspace в начале непустой строки: склеить с текстом выше или выделить блок выше. */
  onBackspaceStart: (html: string) => void;
  /** Вставили несколько абзацев. */
  onPasteBlocks: (head: string, blocks: ArticleBlock[], tail: string) => void;
  /** «## », «- », «> » в начале абзаца: превратить его. */
  onShortcut: (key: string, rest: string) => void;
  /** Абзац начинается с «/»: показать меню блоков с этим запросом (null — убрать). */
  onSlash: (query: string | null) => void;
  /** Открыть форму или выбор — для блоков, которые правятся не по месту. */
  onEdit: () => void;
  /** «+» на поле слева. */
  onInsertBelow: () => void;
  /** Ручка на поле слева: меню блока, с Shift — выделить до этого блока. */
  onHandleClick: (shift: boolean) => void;
  onDragStart: () => void;
  onDragEnd: () => void;
  /** Меню «/» или меню блока — рисуются прямо под блоком. */
  overlay?: ReactNode;
  /** Меню блока открыто: ручка подсвечена. */
  menuOpen: boolean;
  /** Блок входит в выделение нескольких блоков. */
  picked: boolean;
  /**
   * Телефон в режиме «Выбрать несколько»: касание отмечает блок, а не ставит
   * каретку. Содержимое блока на это время глухо к нажатиям.
   */
  picking: boolean;
  onTogglePick: () => void;
};

/**
 * Быстрый ввод в начале абзаца: что набрано → во что превращается.
 * Срабатывает на пробеле после знака — как в Notion, Telegram и Google Docs.
 */
const SHORTCUTS: [RegExp, string][] = [
  [/^###\s/, "h3"],
  [/^##\s/, "h2"],
  [/^[-*•]\s/, "ul"],
  [/^1[.)]\s/, "ol"],
  [/^>\s/, "quote"],
  [/^\[\]\s/, "checklist"],
];

function matchShortcut(html: string): { key: string; rest: string } | null {
  const text = html.replace(/&nbsp;/g, " ");
  for (const [pattern, key] of SHORTCUTS) {
    const match = pattern.exec(text);
    if (match) return { key, rest: text.slice(match[0].length) };
  }
  if (plainText(text) === "---") return { key: "delimiter", rest: "" };
  return null;
}

/**
 * Куда встать ручке, чтобы смотреть на первую строку блока.
 *
 * Внешние отступы содержимого (у заголовка `mt-7`, у разделителя `my-[26px]`)
 * схлопываются сквозь обёртку блока — её рамка начинается прямо с текста.
 * Поэтому ручка стоит от верха обёртки, а не ниже на величину отступа: так
 * она уезжала с заголовка на строку под ним.
 */
function gutterTop(block: ArticleBlock): string {
  if (block.type === "delimiter") return "-top-1.5";
  return "top-0.5";
}

export function EditableBlock(props: Props) {
  const { block, selected, onSelect, onEdit, overlay, menuOpen, picked, picking } = props;
  const meta = BLOCK_META[block.type];
  const inline = meta.edit === "inline" || isInlineImage(block);
  const wrapper = useRef<HTMLDivElement>(null);

  return (
    <div
      ref={wrapper}
      data-block-id={block.id}
      onFocus={picking ? undefined : onSelect}
      onClick={picking ? props.onTogglePick : undefined}
      className="group relative"
    >
      {picked ? (
        // Подложка выделения поверх блока, а не рамка вокруг: рамка
        // раздвинула бы блоки, и текст сдвигался бы на каждое выделение.
        <div
          aria-hidden
          className="pointer-events-none absolute -inset-x-2 -inset-y-0.5 z-10 rounded-lg bg-primary/15 ring-1 ring-primary/40"
        />
      ) : null}
      {picking ? (
        <span
          aria-hidden
          className={`absolute -right-1 -top-1 z-20 flex size-6 items-center justify-center rounded-full border-2 ${
            picked ? "border-primary bg-primary text-white" : "border-gray-300 bg-white dark:bg-gray-800"
          }`}
        >
          {picked ? <Icon name="check" className="text-base" /> : null}
        </span>
      ) : null}

      {/* Поле слева: «+» и ручка. Только там, где поле есть — на телефоне
          строка занимает всю ширину, и действия живут в нижней панели. */}
      <div
        data-gutter
        className={`absolute -left-14 ${gutterTop(block)} hidden items-center gap-0.5 transition-opacity md:flex ${
          selected || menuOpen ? "opacity-100" : "opacity-0 group-hover:opacity-100 focus-within:opacity-100"
        }`}
      >
        <button
          type="button"
          onClick={props.onInsertBelow}
          aria-label="Вставить блок ниже"
          title="Вставить блок ниже"
          className="flex size-7 items-center justify-center rounded-md text-neutral-text-secondary hover:bg-[#eef1f4] dark:hover:bg-gray-700"
        >
          <Icon name="add" className="text-xl" />
        </button>
        <button
          type="button"
          draggable
          onDragStart={(event) => {
            event.dataTransfer.effectAllowed = "move";
            event.dataTransfer.setData("text/plain", block.id);
            if (wrapper.current) event.dataTransfer.setDragImage(wrapper.current, 24, 16);
            props.onDragStart();
          }}
          onDragEnd={props.onDragEnd}
          onClick={(event) => props.onHandleClick(event.shiftKey)}
          aria-label={`${meta.label}: перетащить или открыть меню`}
          aria-expanded={menuOpen}
          title="Перетащить · меню блока"
          className={`flex h-7 w-6 cursor-grab items-center justify-center rounded-md active:cursor-grabbing ${
            menuOpen ? "bg-primary text-white" : "text-neutral-text-secondary hover:bg-[#eef1f4] dark:hover:bg-gray-700"
          }`}
        >
          <Icon name="drag_indicator" className="text-xl" />
        </button>
      </div>

      <div
        className={`${
          selected && !inline && !picked
            ? "rounded-xl outline outline-2 outline-offset-[3px] outline-primary"
            : ""
        } ${picking ? "pointer-events-none select-none" : ""}`}
      >
        {inline ? (
          <InlineBody {...props} />
        ) : (
          <ReadonlyBody
            block={block}
            onPress={(wasSelected) => {
              // Первое нажатие выделяет, второе открывает форму. Двойной
              // щелчок мышью — то же второе нажатие.
              if (wasSelected) onEdit();
              else onSelect();
            }}
            selected={selected}
          />
        )}
      </div>

      {overlay}
    </div>
  );
}

/** Фото, у которого подпись и автор правятся по месту, а не в шторке. */
function isInlineImage(block: ArticleBlock): boolean {
  return block.type === "image" && Boolean(block.data.file.url) && !block.data.ref;
}

/**
 * Готовый вид блока плюс подсказка, когда показывать ещё нечего.
 *
 * Пустой блок-ссылка рисуется в ничто (так же ведёт себя рендер у читателя), и
 * без подсказки автор увидел бы, что «добавление товара ничего не сделало».
 */
function ReadonlyBody({
  block,
  selected,
  onPress,
}: {
  block: ArticleBlock;
  selected: boolean;
  onPress: (wasSelected: boolean) => void;
}) {
  const meta = BLOCK_META[block.type];
  const empty = isEmpty(block);
  // Выделен ли блок был ДО нажатия. По `selected` в момент click судить
  // нельзя: фокус на кнопке уже выделил блок между mousedown и click, и первое
  // же нажатие открывало бы форму.
  const armed = useRef(false);
  const arm = () => {
    armed.current = selected;
  };
  const onClick = () => onPress(armed.current);

  if (empty) {
    return (
      <button
        type="button"
        onPointerDown={arm}
        onKeyDown={arm}
        onClick={onClick}
        className="mb-[22px] flex w-full items-center gap-3 rounded-xl border border-dashed border-gray-300 bg-[#f6f7f8] px-4 py-5 text-left dark:border-gray-600 dark:bg-gray-800"
      >
        <Icon name={meta.icon} className="text-2xl text-gray-400" />
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-bold text-neutral-text dark:text-white">
            {meta.label}
          </span>
          <span className="block text-xs text-neutral-text-secondary">
            Пока пусто. Нажмите, чтобы заполнить.
          </span>
        </span>
      </button>
    );
  }

  // Галерею слоем не накрыть: лента листается пальцем, а свайп по слою уходит
  // в слой, не в ленту. Ссылок внутри нет, проваливаться некуда — нажатие ловит
  // сама обёртка, а пролистывание кликом браузер не считает.
  if (block.type === "gallery") {
    return (
      <div
        role="button"
        tabIndex={0}
        onPointerDown={arm}
        onKeyDown={(event) => {
          if (event.key !== "Enter" && event.key !== " ") return;
          event.preventDefault();
          arm();
          onClick();
        }}
        onClick={onClick}
        aria-label={`${meta.label}: выбрать, повторное нажатие — изменить`}
        className="cursor-pointer rounded-xl"
      >
        <ArticleBlockView block={block} />
      </div>
    );
  }

  return (
    <div className="relative">
      <ArticleBlockView block={block} />
      {/* Слой поверх готового вида: нажатие выделяет блок, а не уходит по
          ссылке внутри карточки. */}
      <button
        type="button"
        onPointerDown={arm}
        onKeyDown={arm}
        onClick={onClick}
        aria-label={`${meta.label}: выбрать, повторное нажатие — изменить`}
        className="absolute inset-0 block cursor-pointer rounded-xl"
      />
    </div>
  );
}

/**
 * Блок, который ещё не заполнили: фото без снимка, товар без товара. Читателю
 * показывать нечего — предпросмотр его пропускает (`<img src="">` иначе
 * заставил бы браузер запросить саму страницу заново).
 */
export function isEmptyBlock(block: ArticleBlock): boolean {
  return isEmpty(block);
}

function isEmpty(block: ArticleBlock): boolean {
  switch (block.type) {
    case "product":
      return !block.data.id;
    case "projectRef":
      return !block.data.id;
    case "productSet":
    case "related":
      return block.data.items.length === 0;
    case "profileRef":
      return !block.data.name.trim();
    case "image":
      return !block.data.file.url && !block.data.ref;
    case "gallery":
      return block.data.images.length === 0;
    case "beforeAfter":
      return !block.data.before || !block.data.after;
    case "callout":
      return block.data.kind === "mistake"
        ? !block.data.wrong.trim() && !block.data.right.trim()
        : block.data.items.every((item) => !item.trim());
    case "steps":
      return block.data.items.every((item) => !item.text.trim() && !item.image);
    case "timeline":
      return block.data.rows.every((row) => !row.name.trim());
    case "estimate":
      return block.data.rows.every((row) => !row.name.trim() && !row.price.trim());
    case "faq":
      return block.data.items.every((item) => !item.q.trim());
    case "table":
      return block.data.content.every((row) => row.every((cell) => !cell.trim()));
    default:
      return false;
  }
}

/** Блоки, которые правятся прямо в тексте статьи. */
function InlineBody({
  block,
  selected,
  patch,
  onSplit,
  onExitList,
  onRemoveEmpty,
  onBackspaceStart,
  onPasteBlocks,
  onShortcut,
  onSlash,
  onEdit,
  onSelect,
  autoFocus,
  placeholder,
}: Props) {
  switch (block.type) {
    case "paragraph":
      return (
        <RichText
          value={block.data.text}
          onChange={(text) => {
            const shortcut = matchShortcut(text);
            if (shortcut && !matchShortcut(block.data.text)) {
              onSlash(null);
              onShortcut(shortcut.key, shortcut.rest);
              return;
            }
            patch({ text });
            const plain = plainText(text);
            onSlash(plain.startsWith("/") && plain.length <= 40 ? plain.slice(1) : null);
          }}
          placeholder={placeholder}
          autoFocus={autoFocus}
          onEnter={onSplit}
          onRemoveEmpty={onRemoveEmpty}
          onBackspaceStart={onBackspaceStart}
          onPasteBlocks={onPasteBlocks}
          className="mb-4 text-base leading-[1.75] text-[#111418] dark:text-gray-100"
        />
      );

    case "header":
      return (
        <div className="mb-[10px] mt-7">
          <RichText
            value={block.data.text}
            onChange={(text) => patch({ ...block.data, text })}
            placeholder={block.data.level === 3 ? "Подраздел" : "Раздел"}
            autoFocus={autoFocus}
            onEnter={(head, tail) => onSplit(head, tail)}
            onRemoveEmpty={onRemoveEmpty}
            onBackspaceStart={onBackspaceStart}
            onPasteBlocks={onPasteBlocks}
            className={`font-bold leading-[1.3] text-[#111418] dark:text-white ${
              block.data.level === 3 ? "text-[19px]" : "text-2xl"
            }`}
          />
        </div>
      );

    case "list": {
      const data = block.data as BlockData["list"];
      const setItem = (index: number, value: string) =>
        patch({ ...data, items: data.items.map((it, i) => (i === index ? value : it)) });
      return (
        <div className="mb-[18px]">
          {data.items.map((item, index) => (
            <div key={index} className="mb-1.5 flex gap-2.5 pl-1">
              <span className="w-5 shrink-0 select-none pt-0.5 text-base leading-[1.75] text-neutral-text-secondary">
                {data.style === "ordered" ? `${index + 1}.` : "•"}
              </span>
              <RichText
                value={item}
                onChange={(value) => setItem(index, value)}
                placeholder="Пункт списка"
                autoFocus={autoFocus && index === data.items.length - 1 ? autoFocus : false}
                onEnter={(head, tail) => {
                  const last = index === data.items.length - 1;
                  if (last && !plainText(head) && !plainText(tail)) {
                    onExitList(data.items.slice(0, -1));
                    return;
                  }
                  const items = [...data.items];
                  items[index] = head;
                  items.splice(index + 1, 0, tail);
                  patch({ ...data, items });
                }}
                onRemoveEmpty={() => {
                  if (data.items.length === 1) onRemoveEmpty();
                  else patch({ ...data, items: data.items.filter((_, i) => i !== index) });
                }}
                className="flex-1 text-base leading-[1.75] text-[#111418] dark:text-gray-100"
              />
            </div>
          ))}
        </div>
      );
    }

    case "checklist": {
      const data = block.data as BlockData["checklist"];
      return (
        <div className="mb-[22px] flex flex-col gap-2">
          {data.items.map((item, index) => (
            <div key={index} className="flex items-start gap-2.5">
              <button
                type="button"
                aria-label={item.checked ? "Снять отметку" : "Отметить"}
                onClick={() =>
                  patch({
                    ...data,
                    items: data.items.map((it, i) =>
                      i === index ? { ...it, checked: !it.checked } : it,
                    ),
                  })
                }
                className={`shrink-0 text-xl ${
                  item.checked ? "text-primary" : "text-[#cbd5e1]"
                }`}
              >
                <Icon name={item.checked ? "check_box" : "check_box_outline_blank"} />
              </button>
              <RichText
                value={item.text}
                onChange={(text) =>
                  patch({
                    ...data,
                    items: data.items.map((it, i) => (i === index ? { ...it, text } : it)),
                  })
                }
                placeholder="Пункт"
                autoFocus={autoFocus && index === data.items.length - 1 ? autoFocus : false}
                onEnter={(head, tail) => {
                  const last = index === data.items.length - 1;
                  if (last && !plainText(head) && !plainText(tail)) {
                    onExitList(data.items.slice(0, -1));
                    return;
                  }
                  const items = [...data.items];
                  items[index] = { ...items[index]!, text: head };
                  items.splice(index + 1, 0, { text: tail, checked: false });
                  patch({ ...data, items });
                }}
                onRemoveEmpty={() => {
                  if (data.items.length === 1) onRemoveEmpty();
                  else patch({ ...data, items: data.items.filter((_, i) => i !== index) });
                }}
                className="flex-1 text-base leading-[1.6] text-[#111418] dark:text-gray-100"
              />
            </div>
          ))}
        </div>
      );
    }

    case "quote": {
      const data = block.data as BlockData["quote"];
      return (
        <blockquote className="mb-[22px] border-l-[3px] border-primary py-1 pl-[18px]">
          <RichText
            value={data.text}
            onChange={(text) => patch({ ...data, text })}
            placeholder="Текст цитаты"
            autoFocus={autoFocus}
            // Подпись под цитатой — тоже содержание: пока она есть, пустой
            // текст цитаты не повод убирать блок целиком.
            onRemoveEmpty={data.caption.trim() ? undefined : onRemoveEmpty}
            className="text-[17px] leading-[1.7] text-[#111418] dark:text-gray-100"
          />
          <input
            value={data.caption}
            onChange={(event) => patch({ ...data, caption: event.target.value })}
            placeholder="Кто это сказал"
            className="mt-2 w-full border-none bg-transparent p-0 text-[13px] text-[#617589] placeholder:text-gray-400 focus:ring-0"
          />
        </blockquote>
      );
    }

    case "highlight": {
      // Врезка набирается обычными полями, а не полем с форматированием:
      // рендер выводит её через переносы строк, разметку внутри он не покажет.
      const data = block.data as BlockData["highlight"];
      return (
        <aside className="mb-[22px] rounded-xl bg-primary/5 px-5 py-4 shadow-[inset_3px_0_0_var(--color-primary)]">
          <input
            value={data.title}
            onChange={(event) => patch({ ...data, title: event.target.value })}
            placeholder="Заголовок врезки, если нужен"
            className="mb-2 w-full border-none bg-transparent p-0 text-[15px] font-bold leading-[1.35] text-[#111418] placeholder:font-normal placeholder:text-gray-400 focus:ring-0"
          />
          <GrowingTextarea
            value={data.text}
            onChange={(text) => patch({ ...data, text })}
            placeholder="Мысль, которую стоит запомнить"
            autoFocus={Boolean(autoFocus)}
          />
        </aside>
      );
    }

    case "delimiter":
      return (
        <p className="my-[26px] select-none text-center text-xs tracking-[8px] text-[#c3cbd4]">
          ◆ ◆ ◆
        </p>
      );

    case "image": {
      // Фото с картинкой: подпись и автор — прямо под снимком, как у читателя.
      // Замена снимка, отметка человека и рекламная пометка — в форме.
      const data = block.data as BlockData["image"];
      return (
        <figure className="mb-[22px]">
          <div className="relative">
            <img
              src={data.file.url}
              alt=""
              onClick={onSelect}
              className="block max-h-[560px] w-full rounded-xl bg-[#f6f7f8] object-contain"
            />
            <button
              type="button"
              onClick={onEdit}
              className={`absolute bottom-2 right-2 flex h-10 items-center gap-1.5 rounded-lg bg-[rgba(17,20,24,.72)] px-3 text-[13px] font-bold text-white transition-opacity ${
                selected ? "opacity-100" : "opacity-0 group-hover:opacity-100 focus:opacity-100"
              }`}
            >
              <Icon name="edit" className="text-[18px]" />
              Заменить и настроить
            </button>
          </div>
          <RichText
            value={data.caption}
            onChange={(caption) => patch({ ...data, caption })}
            placeholder="Подпись к фото"
            singleLine
            className="mt-2 text-[13px] text-neutral-text-secondary dark:text-gray-400"
          />
          <input
            value={data.credit}
            onChange={(event) => patch({ ...data, credit: event.target.value })}
            placeholder="Автор фото — необязательно"
            aria-label="Автор фото"
            className="mt-1 w-full border-none bg-transparent p-0 text-[11px] text-neutral-text-secondary placeholder:text-gray-400 focus:ring-0"
          />
        </figure>
      );
    }

    default:
      return null;
  }
}

/** Многострочное поле, растущее по тексту: у врезки внутренней прокрутки нет. */
function GrowingTextarea({
  value,
  onChange,
  placeholder,
  autoFocus,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  autoFocus: boolean;
}) {
  return (
    <textarea
      ref={(node) => {
        if (!node) return;
        node.style.height = "auto";
        node.style.height = `${node.scrollHeight}px`;
      }}
      autoFocus={autoFocus}
      rows={1}
      value={value}
      onChange={(event) => {
        event.target.style.height = "auto";
        event.target.style.height = `${event.target.scrollHeight}px`;
        onChange(event.target.value);
      }}
      placeholder={placeholder}
      className="w-full resize-none border-none bg-transparent p-0 text-[17px] leading-[1.65] text-[#111418] placeholder:text-gray-400 focus:ring-0"
    />
  );
}
