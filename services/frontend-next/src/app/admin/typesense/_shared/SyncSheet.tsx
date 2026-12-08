"use client";

import { useEffect, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { num } from "@/lib/format";
import { syncFailures, type SyncReport, type SyncSource } from "@/lib/typesense-admin";

/**
 * Выбор стороны, которую считаем правильной.
 *
 * Одна шторка на пресеты, синонимы и стоп-слова. У всех трёх вопрос дословно
 * один: чьё состояние верно и удалять ли в цели лишнее. Три копии этой формы
 * разошлись бы формулировками, а формулировка тут и есть вся защита: ошибка
 * стоит настроек, которые собирали руками.
 *
 * Слово «удалить лишнее» отдельным согласием, а не галочкой по умолчанию:
 * снятая галочка означает «дополнить», и это безопасный ход; поставленная
 * означает «сделать точной копией», и она уносит всё, чего нет у источника.
 */

type Props = {
  open: boolean;
  onClose: () => void;
  title: string;
  /** Что именно синхронизируем: «пресеты», «синонимы», «стоп-слова». */
  what: string;
  /** Строка над выбором: какая коллекция, если экран про коллекцию. */
  scope?: string;
  onSync: (source: SyncSource, deleteMissing: boolean) => Promise<SyncReport>;
  onDone: (report: SyncReport, source: SyncSource) => void;
  onFail: (message: string) => void;
};

export function SyncSheet({
  open,
  onClose,
  title,
  what,
  scope,
  onSync,
  onDone,
  onFail,
}: Props) {
  const [source, setSource] = useState<SyncSource>("db");
  const [deleteMissing, setDeleteMissing] = useState(false);
  const [busy, setBusy] = useState(false);

  // Открыли заново: выбор сбрасывается к безопасному. Иначе «удалить лишнее»,
  // поставленное в прошлый раз, доживает до следующего нажатия и срабатывает
  // на другой коллекции.
  useEffect(() => {
    if (!open) return;
    setSource("db");
    setDeleteMissing(false);
  }, [open]);

  const target = source === "db" ? "Typesense" : "базу";
  const from = source === "db" ? "базы" : "Typesense";

  const run = async () => {
    setBusy(true);
    try {
      const report = await onSync(source, deleteMissing);
      onDone(report, source);
      onClose();
    } catch (error) {
      onFail(error instanceof Error ? error.message : "Синхронизация не выполнена.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      dismissible={!busy}
      title={title}
      subtitle={scope}
      footer={
        <div className="flex gap-2.5">
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="h-11 flex-1 rounded-lg border border-neutral-border text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50 disabled:opacity-40"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={() => void run()}
            disabled={busy}
            className="h-11 flex-1 rounded-lg bg-primary text-sm font-bold text-white transition-colors hover:bg-primary-dark disabled:opacity-40"
          >
            {busy ? "Синхронизируем" : "Синхронизировать"}
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-4 px-1 pb-2">
        <p className="text-sm text-neutral-text-secondary">
          Выберите сторону, состояние которой считаем правильным. {what} этой стороны
          перезапишут другую.
        </p>

        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-sm font-bold text-neutral-text">Что считаем правдой</legend>
          <SourceOption
            checked={source === "db"}
            onSelect={() => setSource("db")}
            title="База данных, затем Typesense"
            text="Значения из PostgreSQL уедут в поисковый движок."
          />
          <SourceOption
            checked={source === "typesense"}
            onSelect={() => setSource("typesense")}
            title="Typesense, затем база данных"
            text="Значения из движка заменят записи в PostgreSQL."
          />
        </fieldset>

        <label
          className={`flex cursor-pointer gap-3 rounded-xl border p-4 transition-colors ${
            deleteMissing
              ? "border-red-300 bg-red-50 text-red-800"
              : "border-neutral-border text-neutral-text"
          }`}
        >
          <input
            type="checkbox"
            checked={deleteMissing}
            onChange={(e) => setDeleteMissing(e.target.checked)}
            className="mt-0.5 size-4 shrink-0 rounded border-gray-300 text-red-600 focus:ring-red-500"
          />
          <span>
            <b className="block text-sm">Удалить в цели лишнее</b>
            <span className="text-xs">
              {target === "базу" ? "База" : "Typesense"} станет точной копией {from}.
            </span>
          </span>
        </label>

        {deleteMissing ? (
          <p className="flex items-start gap-2 rounded-lg bg-red-100 p-3 text-xs font-semibold text-red-800">
            <Icon name="warning" className="mt-0.5 shrink-0 text-[16px]" />
            <span>Записи, которых нет в {from}, будут удалены безвозвратно.</span>
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );
}

function SourceOption({
  checked,
  onSelect,
  title,
  text,
}: {
  checked: boolean;
  onSelect: () => void;
  title: string;
  text: string;
}) {
  return (
    <label
      className={`flex cursor-pointer gap-3 rounded-xl border p-4 transition-colors ${
        checked ? "border-primary bg-blue-50/60" : "border-neutral-border"
      }`}
    >
      <input
        type="radio"
        name="sync-source"
        checked={checked}
        onChange={onSelect}
        className="mt-0.5 size-4 shrink-0 border-gray-300 text-primary focus:ring-primary"
      />
      <span>
        <b className="block text-sm text-neutral-text">{title}</b>
        <span className="text-xs text-neutral-text-secondary">{text}</span>
      </span>
    </label>
  );
}

/**
 * Итог синхронизации словами.
 *
 * Ноль записанного и ноль удалённого это законный ответ: значит стороны уже
 * совпадали. Поэтому числа печатаются всегда, а не только когда они больше нуля.
 */
export function syncReportText(report: SyncReport): string {
  const failed = syncFailures(report);
  const base = `Записано: ${num(report.total_upserted)}, удалено: ${num(report.total_deleted)}.`;
  if (report.total_errors === 0) return base;
  const names = failed.length ? ` Не получилось: ${failed.join(", ")}.` : "";
  return `${base} С ошибками: ${num(report.total_errors)}.${names}`;
}
