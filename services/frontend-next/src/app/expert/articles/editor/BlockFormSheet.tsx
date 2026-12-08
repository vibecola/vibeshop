/* eslint-disable @next/next/no-img-element */
"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { findPeople, type PersonPick } from "@/lib/article-picker";
import {
  BLOCK_META,
  estimateTotal,
  rub,
  timelineTotal,
  daysLabel,
  type ArticleBlock,
  type BlockData,
  type CalloutKind,
  type RefKind,
} from "@/lib/articles";

import {
  AddButton,
  AreaField,
  ChipRow,
  DoneButton,
  Label,
  PhotoSlot,
  RowCard,
  TextField,
} from "./fields";

/**
 * Правка блока формой в шторке.
 *
 * Так правятся блоки, у которых полей больше, чем строк: смета, этапы, шаги,
 * вопросы, таблица, «важное», фотография с подписью и упоминание человека. На
 * экране в 390 точек их нельзя править «по месту»: три колонки сметы не встают
 * в 358 доступных точек ни при каком кегле, а подпись к фотографии и
 * рекламная маркировка не видны в статье вовсе, пока их не заполнили.
 *
 * В самой статье такой блок стоит ровно так, как его увидит читатель, и по
 * нажатию «Изменить» открывается эта форма. Разделение честное: смотрят на
 * результат, правят в форме.
 *
 * Правки применяются сразу, а не по «Готово»: шторку утягивают пальцем вниз, и
 * набранное в ней не должно зависеть от того, каким движением её закрыли.
 */

type Props = {
  block: ArticleBlock | null;
  patch: (blockId: string, data: ArticleBlock["data"]) => void;
  onClose: () => void;
  /** Заливает файл и отдаёт адрес. Знает про статью, которой ещё нет. */
  upload: (file: File) => Promise<string>;
};

export function BlockFormSheet({ block, patch, onClose, upload }: Props) {
  // Пока шторка уезжает вниз, проп уже пуст, а форма ещё видна.
  const shown = useRef<ArticleBlock | null>(null);
  if (block) shown.current = block;
  const current = block ?? shown.current;

  return (
    <BottomSheet
      open={block !== null}
      onClose={onClose}
      title={current ? BLOCK_META[current.type].label : ""}
      subtitle={current ? SUBTITLES[current.type] : undefined}
      footer={<DoneButton onClick={onClose} />}
    >
      {current ? (
        <Body
          block={current}
          patch={(data) => patch(current.id, data)}
          upload={upload}
        />
      ) : null}
    </BottomSheet>
  );
}

/** Подсказка под заголовком шторки: что этот блок делает и чего от него ждать. */
const SUBTITLES: Partial<Record<ArticleBlock["type"], string>> = {
  estimate: "Итог считается сам. Цена за единицу, количество необязательно",
  timeline: "Сроки складываются в общий. Пишите дни числом",
  steps: "Каждый шаг получит номер по порядку",
  faq: "В статье ответы свёрнуты, читатель раскрывает нужный",
  table: "Таблица шире экрана прокручивается вбок, а не обрезается",
  gallery: "Снимки листаются лентой. Первый виден сразу",
  image: "Подпись и авторство фотографии необязательны",
  profileRef: "Карточка человека или компании со ссылкой на профиль",
  callout: "Короткие пункты, а не абзац: врезку читают по диагонали",
  beforeAfter: "Два кадра одного ракурса: до работ и после",
};

function Body({
  block,
  patch,
  upload,
}: {
  block: ArticleBlock;
  patch: (data: ArticleBlock["data"]) => void;
  upload: (file: File) => Promise<string>;
}) {
  switch (block.type) {
    case "image":
      return <ImageForm data={block.data} patch={patch} upload={upload} />;
    case "gallery":
      return <GalleryForm data={block.data} patch={patch} upload={upload} />;
    case "beforeAfter":
      return <BeforeAfterForm data={block.data} patch={patch} upload={upload} />;
    case "table":
      return <TableForm data={block.data} patch={patch} />;
    case "callout":
      return <CalloutForm data={block.data} patch={patch} />;
    case "steps":
      return <StepsForm data={block.data} patch={patch} upload={upload} />;
    case "timeline":
      return <TimelineForm data={block.data} patch={patch} />;
    case "estimate":
      return <EstimateForm data={block.data} patch={patch} />;
    case "faq":
      return <FaqForm data={block.data} patch={patch} />;
    case "profileRef":
      return <ProfileForm data={block.data} patch={patch} upload={upload} />;
    default:
      return null;
  }
}

const COLUMN = "flex flex-col gap-2.5";

// ── Фотография ──────────────────────────────────────────────────────────────

function ImageForm({
  data,
  patch,
  upload,
}: {
  data: BlockData["image"];
  patch: (data: BlockData["image"]) => void;
  upload: (file: File) => Promise<string>;
}) {
  return (
    <div className={COLUMN}>
      <PhotoSlot
        url={data.file.url}
        label="Выбрать фотографию"
        className="aspect-[3/2]"
        onPick={async (file) => patch({ ...data, file: { url: await upload(file) } })}
        onClear={() => patch({ ...data, file: { url: "" } })}
      />
      <TextField
        label="Подпись"
        value={data.caption}
        onChange={(caption) => patch({ ...data, caption })}
        placeholder="Что на снимке"
      />
      <CreditFields
        credit={data.credit}
        ad={data.ad}
        adNote={data.adNote}
        onChange={(next) => patch({ ...data, ...next })}
      />
      <div className="border-t border-gray-100 pt-2.5 dark:border-gray-700">
        <Label>Кто на фото</Label>
        <PeopleField
          kind={data.ref?.kind ?? "specialist"}
          picked={
            data.ref
              ? { id: data.ref.id ?? "", name: data.ref.name, note: data.ref.note, photo: "" }
              : null
          }
          onKind={(kind) =>
            patch({ ...data, ref: { kind, id: null, name: "", note: "" } })
          }
          onPick={(person, kind) =>
            patch({
              ...data,
              ref: { kind, id: person.id, name: person.name, note: person.note },
            })
          }
          onClear={() => patch({ ...data, ref: null })}
        />
        <p className="mt-1.5 text-xs text-neutral-text-secondary">
          Снимок с привязкой встаёт карточкой: имя крупнее подписи, а вся
          карточка ведёт в профиль.
        </p>
      </div>
    </div>
  );
}

function CreditFields({
  credit,
  ad,
  adNote,
  onChange,
}: {
  credit: string;
  ad: boolean;
  adNote: string;
  onChange: (patch: { credit?: string; ad?: boolean; adNote?: string }) => void;
}) {
  return (
    <>
      <TextField
        label="Кто снимал"
        value={credit}
        onChange={(value) => onChange({ credit: value })}
        placeholder="Имя фотографа или студии"
      />
      <label className="flex min-h-11 items-center gap-3 text-[15px] text-neutral-text dark:text-white">
        <input
          type="checkbox"
          checked={ad}
          onChange={(event) => onChange({ ad: event.target.checked })}
          className="size-5 rounded border-gray-300 text-primary focus:ring-primary"
        />
        Это реклама
      </label>
      {/* Состав маркировки автор пишет сам: закон не задаёт единой формы —
          там может быть ИНН, ОГРН или erid. */}
      {ad ? (
        <TextField
          label="Маркировка"
          value={adNote}
          onChange={(value) => onChange({ adNote: value })}
          placeholder="ИНН, ОГРН или erid"
        />
      ) : null}
    </>
  );
}

// ── Галерея ─────────────────────────────────────────────────────────────────

function GalleryForm({
  data,
  patch,
  upload,
}: {
  data: BlockData["gallery"];
  patch: (data: BlockData["gallery"]) => void;
  upload: (file: File) => Promise<string>;
}) {
  return (
    <div className={COLUMN}>
      <div className="grid grid-cols-3 gap-2">
        {data.images.map((url, index) => (
          <div key={`${url}-${index}`} className="relative aspect-[4/3]">
            <img
              src={url}
              alt=""
              className="size-full rounded-lg bg-[#f0f2f4] object-cover"
            />
            <span className="absolute bottom-1 left-1 inline-flex h-5 items-center rounded-full bg-[rgba(17,20,24,.6)] px-1.5 text-[11px] font-bold text-white">
              {index + 1}
            </span>
            <button
              type="button"
              aria-label={`Убрать снимок ${index + 1}`}
              onClick={() =>
                patch({ ...data, images: data.images.filter((_, i) => i !== index) })
              }
              className="absolute right-1 top-1 flex size-8 items-center justify-center rounded-full bg-[rgba(17,20,24,.6)] text-white"
            >
              <Icon name="close" className="text-[16px]" />
            </button>
          </div>
        ))}
        <PhotoSlot
          url=""
          label="Ещё фото"
          onPick={async (file) =>
            patch({ ...data, images: [...data.images, await upload(file)] })
          }
          onClear={() => {}}
        />
      </div>
      <TextField
        label="Подпись"
        value={data.caption}
        onChange={(caption) => patch({ ...data, caption })}
        placeholder="Одна подпись на всю ленту"
      />
    </div>
  );
}

// ── Было и стало ────────────────────────────────────────────────────────────

function BeforeAfterForm({
  data,
  patch,
  upload,
}: {
  data: BlockData["beforeAfter"];
  patch: (data: BlockData["beforeAfter"]) => void;
  upload: (file: File) => Promise<string>;
}) {
  return (
    <div className={COLUMN}>
      <div className="grid grid-cols-2 gap-2">
        <div>
          <Label>Было</Label>
          <PhotoSlot
            url={data.before}
            label="Кадр до работ"
            onPick={async (file) => patch({ ...data, before: await upload(file) })}
            onClear={() => patch({ ...data, before: "" })}
          />
        </div>
        <div>
          <Label>Стало</Label>
          <PhotoSlot
            url={data.after}
            label="Кадр после"
            onPick={async (file) => patch({ ...data, after: await upload(file) })}
            onClear={() => patch({ ...data, after: "" })}
          />
        </div>
      </div>
      <TextField
        label="Подпись"
        value={data.caption}
        onChange={(caption) => patch({ ...data, caption })}
        placeholder="Что изменилось"
      />
      <p className="text-xs text-neutral-text-secondary">
        Читатель видит оба кадра сразу: левая половина «было», правая «стало».
        Снимайте с одной точки, иначе сравнивать будет нечего.
      </p>
    </div>
  );
}

// ── Таблица ─────────────────────────────────────────────────────────────────

function TableForm({
  data,
  patch,
}: {
  data: BlockData["table"];
  patch: (data: BlockData["table"]) => void;
}) {
  const columns = data.content.reduce((max, row) => Math.max(max, row.length), 1);

  function setCell(rowIndex: number, cellIndex: number, value: string) {
    const content = data.content.map((row, r) =>
      r === rowIndex
        ? Array.from({ length: columns }, (_, c) => (c === cellIndex ? value : row[c] ?? ""))
        : row,
    );
    patch({ ...data, content });
  }

  return (
    <div className={COLUMN}>
      <label className="flex min-h-11 items-center gap-3 text-[15px] text-neutral-text dark:text-white">
        <input
          type="checkbox"
          checked={data.withHeadings}
          onChange={(event) => patch({ ...data, withHeadings: event.target.checked })}
          className="size-5 rounded border-gray-300 text-primary focus:ring-primary"
        />
        Первая строка — заголовки
      </label>

      {/* Строками, а не сеткой: три колонки в 358 точках дают поле шириной в
          восемь символов, и заполнять такое на телефоне нечем. */}
      {data.content.map((row, rowIndex) => (
        <RowCard
          key={rowIndex}
          onRemove={
            data.content.length > 1
              ? () => patch({ ...data, content: data.content.filter((_, r) => r !== rowIndex) })
              : undefined
          }
          removeLabel={`Убрать строку ${rowIndex + 1}`}
        >
          <Label>
            {data.withHeadings && rowIndex === 0 ? "Заголовки" : `Строка ${rowIndex + 1}`}
          </Label>
          {Array.from({ length: columns }, (_, cellIndex) => (
            <TextField
              key={cellIndex}
              value={row[cellIndex] ?? ""}
              onChange={(value) => setCell(rowIndex, cellIndex, value)}
              placeholder={`Колонка ${cellIndex + 1}`}
            />
          ))}
        </RowCard>
      ))}

      <div className="flex gap-2">
        <div className="flex-1">
          <AddButton
            label="Строка"
            onClick={() =>
              patch({ ...data, content: [...data.content, Array(columns).fill("")] })
            }
          />
        </div>
        <div className="flex-1">
          <AddButton
            label="Колонка"
            onClick={() =>
              patch({ ...data, content: data.content.map((row) => [...row, ""]) })
            }
          />
        </div>
        {columns > 1 ? (
          <button
            type="button"
            onClick={() =>
              patch({ ...data, content: data.content.map((row) => row.slice(0, -1)) })
            }
            className="flex h-12 items-center justify-center rounded-xl border border-dashed border-gray-300 px-3 text-sm font-bold text-neutral-text-secondary dark:border-gray-600"
          >
            Убрать колонку
          </button>
        ) : null}
      </div>
    </div>
  );
}

// ── Важное ──────────────────────────────────────────────────────────────────

const CALLOUT_OPTIONS: { key: CalloutKind; label: string }[] = [
  { key: "insight", label: "Вывод" },
  { key: "important", label: "Важно" },
  { key: "norm", label: "Нормы" },
  { key: "mistake", label: "Ошибка" },
];

const CALLOUT_HEADS: Record<CalloutKind, string> = {
  insight: "Ключевые выводы",
  important: "Важно",
  norm: "По нормам",
  mistake: "Ошибка",
};

function CalloutForm({
  data,
  patch,
}: {
  data: BlockData["callout"];
  patch: (data: BlockData["callout"]) => void;
}) {
  return (
    <div className={COLUMN}>
      <ChipRow
        options={CALLOUT_OPTIONS}
        value={data.kind}
        onChange={(kind) =>
          patch({
            ...data,
            kind,
            // Заголовок по умолчанию едет за видом врезки, свой — остаётся.
            title:
              !data.title.trim() || data.title === CALLOUT_HEADS[data.kind]
                ? CALLOUT_HEADS[kind]
                : data.title,
          })
        }
      />

      {data.kind === "mistake" ? (
        <>
          <AreaField
            label="Так делают чаще всего"
            value={data.wrong}
            onChange={(wrong) => patch({ ...data, wrong })}
            placeholder="Распространённая ошибка"
          />
          <AreaField
            label="Как правильно"
            value={data.right}
            onChange={(right) => patch({ ...data, right })}
            placeholder="Что делать вместо этого"
          />
        </>
      ) : (
        <>
          <TextField
            label="Заголовок врезки"
            value={data.title}
            onChange={(title) => patch({ ...data, title })}
            placeholder={CALLOUT_HEADS[data.kind]}
          />
          {data.items.map((item, index) => (
            <RowCard
              key={index}
              onRemove={
                data.items.length > 1
                  ? () => patch({ ...data, items: data.items.filter((_, i) => i !== index) })
                  : undefined
              }
              removeLabel={`Убрать пункт ${index + 1}`}
            >
              <AreaField
                rows={2}
                value={item}
                onChange={(value) =>
                  patch({
                    ...data,
                    items: data.items.map((it, i) => (i === index ? value : it)),
                  })
                }
                placeholder="Одна мысль в одном пункте"
              />
            </RowCard>
          ))}
          <AddButton
            label="Добавить пункт"
            onClick={() => patch({ ...data, items: [...data.items, ""] })}
          />
        </>
      )}
    </div>
  );
}

// ── Шаги ────────────────────────────────────────────────────────────────────

function StepsForm({
  data,
  patch,
  upload,
}: {
  data: BlockData["steps"];
  patch: (data: BlockData["steps"]) => void;
  upload: (file: File) => Promise<string>;
}) {
  const set = (index: number, next: Partial<BlockData["steps"]["items"][number]>) =>
    patch({
      ...data,
      items: data.items.map((item, i) => (i === index ? { ...item, ...next } : item)),
    });

  return (
    <div className={COLUMN}>
      <TextField
        label="Заголовок"
        value={data.title}
        onChange={(title) => patch({ ...data, title })}
        placeholder="Пошаговая инструкция"
      />
      {data.items.map((item, index) => (
        <RowCard
          key={index}
          onRemove={
            data.items.length > 1
              ? () => patch({ ...data, items: data.items.filter((_, i) => i !== index) })
              : undefined
          }
          removeLabel={`Убрать шаг ${index + 1}`}
        >
          <Label>Шаг {index + 1}</Label>
          <TextField
            value={item.text}
            onChange={(text) => set(index, { text })}
            placeholder="Что сделать"
          />
          <AreaField
            rows={2}
            value={item.note}
            onChange={(note) => set(index, { note })}
            placeholder="Пояснение, если нужно"
          />
          <div className="w-1/2">
            <PhotoSlot
              url={item.image}
              label="Фото шага"
              onPick={async (file) => set(index, { image: await upload(file) })}
              onClear={() => set(index, { image: "" })}
            />
          </div>
        </RowCard>
      ))}
      <AddButton
        label="Добавить шаг"
        onClick={() => patch({ ...data, items: [...data.items, { text: "", note: "", image: "" }] })}
      />
    </div>
  );
}

// ── Этапы и сроки ───────────────────────────────────────────────────────────

function TimelineForm({
  data,
  patch,
}: {
  data: BlockData["timeline"];
  patch: (data: BlockData["timeline"]) => void;
}) {
  const set = (index: number, next: Partial<BlockData["timeline"]["rows"][number]>) =>
    patch({
      ...data,
      rows: data.rows.map((row, i) => (i === index ? { ...row, ...next } : row)),
    });

  return (
    <div className={COLUMN}>
      <TextField
        label="Заголовок"
        value={data.title}
        onChange={(title) => patch({ ...data, title })}
        placeholder="Этапы и сроки"
      />
      {data.rows.map((row, index) => (
        <RowCard
          key={index}
          onRemove={
            data.rows.length > 1
              ? () => patch({ ...data, rows: data.rows.filter((_, i) => i !== index) })
              : undefined
          }
          removeLabel={`Убрать этап ${index + 1}`}
        >
          <TextField
            value={row.name}
            onChange={(name) => set(index, { name })}
            placeholder="Название этапа"
          />
          <div className="flex gap-2">
            <TextField
              className="flex-1"
              label="Пояснение"
              value={row.note}
              onChange={(note) => set(index, { note })}
              placeholder="Необязательно"
            />
            <TextField
              className="w-24 shrink-0"
              label="Дней"
              numeric
              value={row.days}
              onChange={(days) => set(index, { days })}
              placeholder="0"
            />
          </div>
        </RowCard>
      ))}
      <AddButton
        label="Добавить этап"
        onClick={() => patch({ ...data, rows: [...data.rows, { name: "", note: "", days: "" }] })}
      />
      <div className="flex items-baseline justify-between border-t border-gray-200 pt-3 dark:border-gray-700">
        <span className="text-[13px] font-bold text-neutral-text-secondary">Всего</span>
        <span className="text-lg font-bold text-neutral-text dark:text-white">
          {daysLabel(timelineTotal(data.rows))}
        </span>
      </div>
      <TextField
        label="Сноска"
        value={data.note}
        onChange={(note) => patch({ ...data, note })}
        placeholder="Например: сроки без учёта поставки"
      />
    </div>
  );
}

// ── Расчёт стоимости ────────────────────────────────────────────────────────

function EstimateForm({
  data,
  patch,
}: {
  data: BlockData["estimate"];
  patch: (data: BlockData["estimate"]) => void;
}) {
  const set = (index: number, next: Partial<BlockData["estimate"]["rows"][number]>) =>
    patch({
      ...data,
      rows: data.rows.map((row, i) => (i === index ? { ...row, ...next } : row)),
    });

  return (
    <div className={COLUMN}>
      <TextField
        label="Заголовок"
        value={data.title}
        onChange={(title) => patch({ ...data, title })}
        placeholder="Расчёт стоимости"
      />
      {data.rows.map((row, index) => (
        <RowCard
          key={index}
          onRemove={
            data.rows.length > 1
              ? () => patch({ ...data, rows: data.rows.filter((_, i) => i !== index) })
              : undefined
          }
          removeLabel={`Убрать строку ${index + 1}`}
        >
          <TextField
            value={row.name}
            onChange={(name) => set(index, { name })}
            placeholder="Что считаем"
          />
          <div className="flex gap-2">
            <TextField
              className="w-24 shrink-0"
              label="Кол-во"
              numeric
              value={row.qty}
              onChange={(qty) => set(index, { qty })}
              placeholder="1"
            />
            <TextField
              className="flex-1"
              label="Цена за единицу"
              numeric
              value={row.price}
              onChange={(price) => set(index, { price })}
              placeholder="0"
            />
          </div>
          <p className="text-right text-[13px] text-neutral-text-secondary">
            за строку{" "}
            <strong className="text-neutral-text dark:text-white">
              {rub(estimateTotal([row]))}
            </strong>
          </p>
        </RowCard>
      ))}
      <AddButton
        label="Добавить строку"
        onClick={() => patch({ ...data, rows: [...data.rows, { name: "", qty: "", price: "" }] })}
      />
      <div className="flex items-baseline justify-between border-t border-gray-200 pt-3 dark:border-gray-700">
        <span className="text-[13px] font-bold text-neutral-text-secondary">Итого</span>
        <span className="text-[22px] font-bold text-neutral-text dark:text-white">
          {rub(estimateTotal(data.rows))}
        </span>
      </div>
      <TextField
        label="Сноска под таблицей"
        value={data.note}
        onChange={(note) => patch({ ...data, note })}
        placeholder="Цены ориентировочные, на дату публикации"
      />
    </div>
  );
}

// ── Вопросы и ответы ────────────────────────────────────────────────────────

function FaqForm({
  data,
  patch,
}: {
  data: BlockData["faq"];
  patch: (data: BlockData["faq"]) => void;
}) {
  const set = (index: number, next: Partial<BlockData["faq"]["items"][number]>) =>
    patch({
      ...data,
      items: data.items.map((item, i) => (i === index ? { ...item, ...next } : item)),
    });

  return (
    <div className={COLUMN}>
      <TextField
        label="Заголовок"
        value={data.title}
        onChange={(title) => patch({ ...data, title })}
        placeholder="Частые вопросы"
      />
      {data.items.map((item, index) => (
        <RowCard
          key={index}
          onRemove={
            data.items.length > 1
              ? () => patch({ ...data, items: data.items.filter((_, i) => i !== index) })
              : undefined
          }
          removeLabel={`Убрать вопрос ${index + 1}`}
        >
          <TextField
            value={item.q}
            onChange={(q) => set(index, { q })}
            placeholder="Вопрос"
          />
          <AreaField
            rows={3}
            value={item.a}
            onChange={(a) => set(index, { a })}
            placeholder="Ответ"
          />
        </RowCard>
      ))}
      <AddButton
        label="Добавить вопрос"
        onClick={() => patch({ ...data, items: [...data.items, { q: "", a: "" }] })}
      />
    </div>
  );
}

// ── Специалист или компания ─────────────────────────────────────────────────

function ProfileForm({
  data,
  patch,
  upload,
}: {
  data: BlockData["profileRef"];
  patch: (data: BlockData["profileRef"]) => void;
  upload: (file: File) => Promise<string>;
}) {
  // Новый человек в карточке — подпись и фото снова его, из профиля.
  const reset = ({ photoCustom: _p, noteCustom: _n, ...rest }: BlockData["profileRef"]) => rest;
  const linked = Boolean(data.id);
  const [restoring, setRestoring] = useState(false);

  // Подпись профиля редактор помнит только с момента выбора человека, поэтому
  // за ней сходим в тот же поиск. Не нашли (профиль скрыт, сеть) — просто
  // снимаем флаг: при следующем открытии статьи сервер подставит подпись сам.
  async function restoreNote() {
    setRestoring(true);
    let note = data.note;
    try {
      const found = await findPeople(data.kind, data.name);
      note = found.map((row) => row.value).find((p) => p.id === data.id)?.note ?? note;
    } catch {
      // флаг снимается и без свежей подписи
    }
    const { noteCustom: _n, ...rest } = data;
    patch({ ...rest, note });
    setRestoring(false);
  }

  return (
    <div className={COLUMN}>
      <PeopleField
        kind={data.kind}
        picked={data.name ? { id: data.id ?? "", name: data.name, note: data.note, photo: data.photo } : null}
        onKind={(kind) => patch({ ...reset(data), kind, id: null, name: "", note: "", photo: "" })}
        onPick={(person, kind) =>
          patch({ ...reset(data), kind, id: person.id, name: person.name, note: person.note, photo: person.photo })
        }
        onClear={() => patch({ ...reset(data), id: null, name: "", note: "", photo: "" })}
      />
      {data.name ? (
        <>
          <div>
            <TextField
              label="Подпись под именем"
              value={data.note}
              onChange={(note) => patch({ ...data, note, ...(linked ? { noteCustom: true } : {}) })}
              placeholder="Например: главный архитектор бюро"
            />
            {linked ? (
              <p className="mt-1 text-[13px] text-neutral-text-secondary">
                {data.noteCustom ? (
                  <>
                    Своя подпись — профиль её не меняет.{" "}
                    <button
                      type="button"
                      onClick={restoreNote}
                      disabled={restoring}
                      className="font-bold text-primary disabled:opacity-50"
                    >
                      Вернуть из профиля
                    </button>
                  </>
                ) : (
                  "Из профиля и меняется вместе с ним. Исправите — в статье останется ваш текст."
                )}
              </p>
            ) : null}
          </div>
          <AreaField
            label="Контакты"
            rows={3}
            value={data.contacts}
            onChange={(contacts) => patch({ ...data, contacts })}
            placeholder={"Адрес\nТелефон\nСайт"}
          />
          <div>
            <Label>Своё фото вместо аватара</Label>
            <div className="w-1/2">
              <PhotoSlot
                url={data.photo}
                label="Загрузить снимок"
                onPick={async (file) =>
                  patch({ ...data, photo: await upload(file), ...(linked ? { photoCustom: true } : {}) })
                }
                onClear={() => {
                  const { photoCustom: _p, ...rest } = data;
                  patch({ ...rest, photo: "" });
                }}
              />
            </div>
          </div>
          <CreditFields
            credit={data.credit}
            ad={data.ad}
            adNote={data.adNote}
            onChange={(next) => patch({ ...data, ...next })}
          />
        </>
      ) : null}
    </div>
  );
}

/**
 * Поиск человека или компании прямо в форме, а не отдельной шторкой.
 *
 * Шторка поверх шторки на телефоне закрывает собой то, ради чего её открыли, и
 * возвращает вопрос «как отсюда выйти». Здесь поиск — просто ещё одно поле:
 * набрали, выбрали, вместо списка встала карточка.
 */
function PeopleField({
  kind,
  picked,
  onKind,
  onPick,
  onClear,
}: {
  kind: RefKind;
  picked: PersonPick | null;
  onKind: (kind: RefKind) => void;
  onPick: (person: PersonPick, kind: RefKind) => void;
  onClear: () => void;
}) {
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<PersonPick[]>([]);
  const [state, setState] = useState<"idle" | "loading" | "error">("idle");
  const requestId = useRef(0);

  useEffect(() => {
    if (picked) return;
    const id = ++requestId.current;
    setState("loading");
    const timer = setTimeout(async () => {
      try {
        const found = await findPeople(kind, query);
        if (id !== requestId.current) return;
        setRows(found.map((row) => row.value));
        setState("idle");
      } catch {
        if (id !== requestId.current) return;
        setState("error");
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [kind, query, picked]);

  // Сравнение вынесено из `name={...}`: генератор карты значков берёт ИЗ этих
  // скобок все строковые литералы разом, и «company» уехало бы в карту как имя
  // иконки — с падением `npm run icons:generate` на несуществующем контуре.
  const company = kind === "company";

  if (picked) {
    return (
      <div className="flex items-center gap-3 rounded-xl border border-gray-200 bg-white p-3 dark:border-gray-700 dark:bg-[#1a2632]">
        {picked.photo ? (
          <img src={picked.photo} alt="" className="size-12 shrink-0 rounded-full object-cover" />
        ) : (
          <span className="flex size-12 shrink-0 items-center justify-center rounded-full bg-[#f0f2f4] dark:bg-gray-800">
            <Icon name={company ? "storefront" : "person"} className="text-gray-400" />
          </span>
        )}
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[15px] font-bold text-neutral-text dark:text-white">
            {picked.name}
          </span>
          <span className="block truncate text-[13px] text-neutral-text-secondary">
            {picked.note || (kind === "company" ? "Компания" : "Специалист")}
          </span>
        </span>
        <button
          type="button"
          onClick={onClear}
          className="h-11 shrink-0 rounded-lg px-3 text-[13px] font-bold text-neutral-text-secondary"
        >
          Заменить
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <ChipRow
        options={[
          { key: "specialist" as RefKind, label: "Специалист" },
          { key: "company" as RefKind, label: "Компания" },
        ]}
        value={kind}
        onChange={onKind}
      />
      <label className="flex h-11 items-center gap-2.5 rounded-lg bg-[#f0f2f4] px-3 dark:bg-gray-800">
        <Icon name="search" className="text-xl text-gray-400" />
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={kind === "company" ? "Название компании" : "Имя специалиста"}
          className="min-w-0 flex-1 border-none bg-transparent p-0 text-[15px] focus:ring-0"
        />
      </label>

      {state === "error" ? (
        <p className="py-4 text-center text-sm text-neutral-text-secondary">
          Поиск сейчас недоступен. Попробуйте позже.
        </p>
      ) : null}

      <div className="max-h-64 overflow-y-auto">
        {rows.map((person) => (
          <button
            key={person.id}
            type="button"
            onClick={() => onPick(person, kind)}
            className="flex min-h-[56px] w-full items-center gap-3 border-b border-gray-100 px-1 py-2 text-left last:border-b-0 dark:border-gray-700"
          >
            {person.photo ? (
              <img src={person.photo} alt="" className="size-10 shrink-0 rounded-full object-cover" />
            ) : (
              <span className="size-10 shrink-0 rounded-full bg-[#f0f2f4] dark:bg-gray-800" />
            )}
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-semibold text-neutral-text dark:text-white">
                {person.name}
              </span>
              <span className="block truncate text-xs text-neutral-text-secondary">
                {person.note}
              </span>
            </span>
          </button>
        ))}
        {state === "idle" && rows.length === 0 ? (
          <p className="py-4 text-center text-sm text-neutral-text-secondary">
            Никого не нашлось.
          </p>
        ) : null}
      </div>
    </div>
  );
}
