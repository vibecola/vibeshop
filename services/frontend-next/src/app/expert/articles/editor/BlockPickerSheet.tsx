"use client";

import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { BLOCK_META, type BlockType } from "@/lib/articles";

import { insertGroups, searchBlocks } from "./blockCatalog";

/**
 * «Вставить блок» — шторка вместо плюса на поле слева.
 *
 * В Editor.js плюс стоит в отступе слева от строки. На телефоне этого отступа
 * нет вовсе: строка занимает всю ширину, плюс уезжает за край, и добавить блок
 * оказывается физически нечем — ровно этим старый экран и был непригоден с
 * телефона. (На компьютере тот же список открывает «/» в пустой строке.)
 *
 * Двадцать блоков помещаются на экран без прокрутки, плиткой по четыре.
 * Абзаца среди них нет: его не выбирают, его пишут. Поиск — не замена
 * плиткам, а дорога для тех, кто знает блок под другим именем: «цена» найдёт
 * «Расчёт стоимости», «до и после» — «Было и стало».
 */

type Props = {
  open: boolean;
  onClose: () => void;
  onPick: (type: BlockType) => void;
  /** «Вставить после абзаца» — куда встанет блок. */
  title: string;
};

export function BlockPickerSheet({ open, onClose, onPick, title }: Props) {
  const [query, setQuery] = useState("");

  useEffect(() => {
    if (open) setQuery("");
  }, [open]);

  const found = query.trim() ? searchBlocks(query) : null;

  const tile = (type: BlockType) => (
    <button
      key={type}
      type="button"
      onClick={() => {
        onClose();
        onPick(type);
      }}
      className="flex h-[68px] flex-col items-center justify-center gap-1.5 rounded-xl border border-gray-200 bg-white px-1 text-center transition-colors active:bg-primary/10 dark:border-gray-700 dark:bg-gray-800"
    >
      <Icon name={BLOCK_META[type].icon} className="text-[22px] text-primary-dark dark:text-primary" />
      <span className="text-[12px] font-semibold leading-tight text-neutral-text dark:text-white">
        {BLOCK_META[type].label}
      </span>
    </button>
  );

  return (
    <BottomSheet open={open} onClose={onClose} title={title}>
      <label className="mb-3 flex h-11 items-center gap-2.5 rounded-[10px] bg-[#f0f2f4] px-3 text-neutral-text-secondary dark:bg-gray-800">
        <Icon name="search" className="text-xl" />
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Найти: цена, шаги, до и после…"
          aria-label="Найти блок"
          className="min-w-0 flex-1 border-none bg-transparent p-0 text-base text-neutral-text placeholder:text-gray-500 focus:ring-0 dark:text-white"
        />
      </label>

      {found ? (
        found.length ? (
          <div className="grid grid-cols-4 gap-2">{found.map(tile)}</div>
        ) : (
          <p className="py-6 text-center text-sm text-neutral-text-secondary">
            Такого блока нет. Попробуйте другое слово.
          </p>
        )
      ) : (
        <div className="flex flex-col gap-3">
          {insertGroups().map(({ group, types }) => (
            <div key={group}>
              <p className="mb-1.5 text-[13px] font-bold text-neutral-text-secondary">{group}</p>
              <div className="grid grid-cols-4 gap-2">{types.map(tile)}</div>
            </div>
          ))}
          <p className="text-[13px] leading-snug text-neutral-text-secondary">
            Абзац выбирать не нужно — просто пишите.
          </p>
        </div>
      )}
    </BottomSheet>
  );
}
