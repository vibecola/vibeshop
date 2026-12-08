"use client";

import { useState } from "react";

import { Icon } from "@/components/icons";
import { InfoPopover } from "@/components/cabinet/InfoPopover";

/**
 * Технологии и материалы — теги, которые набирают руками.
 *
 * Разделителей три, и все три из оригинала: Enter, запятая и вставка из буфера
 * (там строка обычно уже перечислена через запятую). Потеря фокуса тоже
 * добавляет набранное: человек напечатал «мрамор» и нажал «Сохранить» — без
 * этого слово молча пропадало бы, потому что Enter он не нажимал.
 *
 * Повтор не добавляется, сравнение без учёта регистра: «Паркет» и «паркет» —
 * один материал, а два одинаковых тега в карточке выглядят опечаткой.
 */

const MAX_LENGTH = 100;

type Props = {
  technologies: string[];
  onChange: (technologies: string[]) => void;
};

export function TechnologiesSection({ technologies, onChange }: Props) {
  const [draft, setDraft] = useState("");

  function add(raw: string) {
    const value = raw.trim().slice(0, MAX_LENGTH);
    if (!value) return;
    if (technologies.some((tech) => tech.toLowerCase() === value.toLowerCase())) return;
    onChange([...technologies, value]);
  }

  function addMany(raw: string) {
    const values = raw.split(",");
    const next = [...technologies];
    for (const part of values) {
      const value = part.trim().slice(0, MAX_LENGTH);
      if (!value) continue;
      if (next.some((tech) => tech.toLowerCase() === value.toLowerCase())) continue;
      next.push(value);
    }
    if (next.length !== technologies.length) onChange(next);
  }

  return (
    <section className="rounded-xl border border-gray-100 bg-white p-5 shadow-sm md:p-8 dark:border-gray-700 dark:bg-[#1a2632]">
      <div className="mb-5">
        <h2 className="flex items-center gap-2 text-base font-bold text-neutral-text dark:text-white">
          <Icon name="construction" className="text-[22px] text-primary" />
          Технологии и материалы
          <InfoPopover label="Как заполнять технологии и материалы" small>
            Перечислите через запятую основные материалы или технологии,
            использованные в проекте.
          </InfoPopover>
        </h2>
        <p className="mt-1 text-xs text-gray-400">
          Основные материалы и технологии, использованные в проекте.
        </p>
      </div>

      <input
        type="text"
        value={draft}
        maxLength={MAX_LENGTH}
        autoComplete="off"
        aria-label="Добавить материал или технологию"
        placeholder="Паркет, мрамор, МДФ... (Enter или запятая)"
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== "Enter" && event.key !== ",") return;
          event.preventDefault();
          add(draft);
          setDraft("");
        }}
        onBlur={() => {
          if (!draft.trim()) return;
          add(draft);
          setDraft("");
        }}
        onPaste={(event) => {
          const pasted = event.clipboardData.getData("text");
          if (!pasted.includes(",")) return;
          event.preventDefault();
          addMany(pasted);
          setDraft("");
        }}
        className="block w-full rounded-lg border-none bg-[#f0f2f4] px-4 py-3 text-sm text-gray-900 transition-all placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary dark:bg-gray-800 dark:text-white dark:focus:bg-gray-900"
      />

      {technologies.length ? (
        <div className="mt-3 flex flex-wrap gap-2">
          {technologies.map((tech) => (
            <span
              key={tech}
              className="inline-flex items-center gap-1.5 rounded-lg border border-primary/20 bg-primary/10 py-1.5 pl-3 pr-2 text-sm font-medium text-primary"
            >
              {tech}
              <button
                type="button"
                title="Удалить"
                aria-label={`Удалить «${tech}»`}
                onClick={() => onChange(technologies.filter((item) => item !== tech))}
                className="-my-1.5 -mr-1 flex size-7 items-center justify-center rounded-full text-primary/60 transition-colors hover:bg-red-100 hover:text-red-500 dark:hover:bg-red-900/40"
              >
                <Icon name="close" className="text-[13px]" />
              </button>
            </span>
          ))}
        </div>
      ) : null}
    </section>
  );
}
