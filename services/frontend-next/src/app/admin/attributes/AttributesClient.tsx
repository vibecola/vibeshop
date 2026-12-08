"use client";

import { useEffect, useMemo, useState } from "react";

import { usePhone } from "@/components/cabinet/usePhone";
import { useToast } from "@/components/ui/Toast";
import { num } from "@/lib/format";
import {
  ATTRIBUTE_UNIT_MAX,
  FILTER_TYPES,
  VALUE_TYPE_CLASS,
  fetchAttributes,
  updateAttribute,
  valueTypeLabel,
  type AttributeSummary,
} from "@/lib/admin-attributes";
import { AdminError } from "@/components/admin/States";

/**
 * Справочник характеристик — /admin/attributes.
 *
 * Порт инлайнового скрипта из `templates/admin/attributes.html`.
 *
 * **Справочник читается целиком, а поиск идёт на экране.** Оригинал спрашивал
 * сервер на каждую букву и с `limit=50`: из трёхсот с лишним характеристик было
 * видно пятьдесят, а подпись под поиском при этом гласила «50 атрибутов». Так
 * же читает справочник соседний `/admin/catalog-attributes`, и функция там
 * одна на оба экрана.
 *
 * Правки уходят на сервер сразу, как в оригинале: у строки нет ни «Сохранить»,
 * ни отмены, и копить их значило бы завести и то и другое. Отказ возвращает
 * поле к прежнему значению: показать переключатель включённым, когда сервер его
 * не включил, хуже, чем не переключить.
 */

type State = "loading" | "ready" | "error";
type Tab = "all" | "filterable";

export function AttributesClient() {
  const toast = useToast();
  const phone = usePhone();
  const [attributes, setAttributes] = useState<AttributeSummary[]>([]);
  const [state, setState] = useState<State>("loading");
  const [search, setSearch] = useState("");
  const [tab, setTab] = useState<Tab>("all");
  /** Повтор после ошибки: меняется кнопкой «Повторить» и перезапускает загрузку. */
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    setState("loading");
    void fetchAttributes()
      .then((list) => {
        if (!alive) return;
        setAttributes(list);
        setState("ready");
      })
      .catch(() => {
        if (alive) setState("error");
      });
    return () => {
      alive = false;
    };
  }, [attempt]);

  const visible = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return attributes
      .filter((attribute) => tab === "all" || attribute.is_filterable)
      .filter((attribute) => !needle || attribute.name.toLowerCase().includes(needle));
  }, [attributes, search, tab]);

  function applySaved(saved: AttributeSummary) {
    setAttributes((prev) =>
      prev.map((attribute) => (attribute.id === saved.id ? { ...attribute, ...saved } : attribute)),
    );
  }

  return (
    <>
      <div className="rounded-xl border border-gray-100 bg-white p-4 shadow-sm">
        <div className="flex flex-col items-start gap-3 sm:flex-row sm:items-center">
          <div className="relative w-full sm:max-w-xs">
            <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xl text-gray-400">
              search
            </span>
            <input
              type="text"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Поиск по названию..."
              aria-label="Поиск по названию"
              className="block w-full rounded-lg border-none bg-[#f0f2f4] py-2.5 pl-10 pr-3 text-sm text-gray-900 transition-colors placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary"
            />
          </div>

          <div className="flex shrink-0 items-center gap-1 rounded-lg bg-[#f0f2f4] p-1">
            <button
              type="button"
              aria-pressed={tab === "all"}
              onClick={() => setTab("all")}
              className={`min-h-10 rounded-lg px-3 py-1.5 text-sm transition-colors md:min-h-0 ${
                tab === "all"
                  ? "bg-primary/10 font-semibold text-primary"
                  : "font-medium text-gray-600 hover:text-gray-900"
              }`}
            >
              Все
            </button>
            <button
              type="button"
              aria-pressed={tab === "filterable"}
              onClick={() => setTab("filterable")}
              className={`flex min-h-10 items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm transition-colors md:min-h-0 ${
                tab === "filterable"
                  ? "bg-primary/10 font-semibold text-primary"
                  : "font-medium text-gray-600 hover:text-gray-900"
              }`}
            >
              <span className="material-symbols-outlined text-base">filter_list</span>
              Только фильтры
            </button>
          </div>

          {state === "ready" ? (
            <p className="text-xs text-gray-400 sm:ml-auto">
              {visible.length === attributes.length
                ? `Всего ${num(attributes.length)}`
                : `Показано ${num(visible.length)} из ${num(attributes.length)}`}
            </p>
          ) : null}
        </div>
      </div>

      {state === "loading" ? (
        <div className="overflow-hidden rounded-xl border border-gray-100 bg-white shadow-sm">
          {Array.from({ length: 6 }, (_, index) => (
            <div
              key={index}
              className="flex animate-pulse items-center gap-4 border-b border-gray-50 px-6 py-4 last:border-0"
            >
              <div className="h-4 w-1/3 rounded bg-gray-200" />
              <div className="h-4 w-16 rounded bg-gray-200" />
              <div className="ml-auto h-6 w-10 rounded bg-gray-200" />
              <div className="h-8 w-28 rounded bg-gray-200" />
              <div className="h-8 w-20 rounded bg-gray-200" />
            </div>
          ))}
        </div>
      ) : null}

      {state === "error" ? (
        <AdminError text="Не удалось загрузить справочник." onRetry={() => setAttempt((n) => n + 1)} />
      ) : null}

      {state === "ready" && visible.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-4 rounded-xl border border-gray-100 bg-white py-16 text-center shadow-sm">
          <span className="material-symbols-outlined text-[52px] text-gray-300">search_off</span>
          <div className="flex flex-col gap-1">
            <p className="text-base font-semibold text-neutral-text">Ничего не найдено</p>
            <p className="text-sm text-neutral-text-secondary">
              Измените запрос или переключите вкладку.
            </p>
          </div>
        </div>
      ) : null}

      {/* На телефоне — карточка на характеристику: таблица в 720px уезжала
          за край вместе с переключателем «В фильтрах». Одно дерево строки на
          обе ширины (`AttributeRow` с `card`), а не две копии: у них одни
          обработчики и одно состояние занятости. */}
      {state === "ready" && visible.length > 0 && phone ? (
        <div className="flex flex-col gap-2.5">
          {visible.map((attribute) => (
            <AttributeRow
              key={attribute.id}
              attribute={attribute}
              card
              onSaved={applySaved}
              onFailed={(message) => toast(message, "error")}
              onDone={() => toast("Сохранено")}
            />
          ))}
        </div>
      ) : null}

      {state === "ready" && visible.length > 0 && !phone ? (
        <div className="overflow-x-auto rounded-xl border border-gray-100 bg-white shadow-sm">
          <table className="w-full min-w-[720px] text-sm">
            <thead>
              <tr className="border-b border-gray-100 text-xs uppercase tracking-wide text-neutral-text-secondary">
                <th className="w-[35%] px-6 py-3 text-left font-semibold">Название</th>
                <th className="px-4 py-3 text-left font-semibold">Вид значения</th>
                <th className="px-4 py-3 text-center font-semibold">В фильтрах</th>
                <th className="px-4 py-3 text-left font-semibold">Как рисовать</th>
                <th className="px-4 py-3 text-left font-semibold">Единица</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((attribute) => (
                <AttributeRow
                  key={attribute.id}
                  attribute={attribute}
                  onSaved={applySaved}
                  onFailed={(message) => toast(message, "error")}
                  onDone={() => toast("Сохранено")}
                />
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {state === "ready" ? (
        <p className="text-xs leading-relaxed text-neutral-text-secondary">
          «Вид значения» говорит, как значение хранится, «как рисовать» отвечает за фильтр в
          приложении. Единица бывает только у числовых характеристик. Что из этого обязательно
          на конкретной полке, решается на соседнем экране «Характеристики категорий».
        </p>
      ) : null}
    </>
  );
}

function AttributeRow({
  attribute,
  card = false,
  onSaved,
  onFailed,
  onDone,
}: {
  attribute: AttributeSummary;
  /** Карточка вместо строки таблицы: телефон. */
  card?: boolean;
  onSaved: (saved: AttributeSummary) => void;
  onFailed: (message: string) => void;
  onDone: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [unit, setUnit] = useState(attribute.unit ?? "");

  useEffect(() => {
    setUnit(attribute.unit ?? "");
  }, [attribute.unit]);

  const numeric = attribute.value_type === "number";

  async function save(patch: Parameters<typeof updateAttribute>[1]) {
    setBusy(true);
    try {
      onSaved(await updateAttribute(attribute, patch));
      onDone();
    } catch (caught: unknown) {
      setUnit(attribute.unit ?? "");
      onFailed(caught instanceof Error ? caught.message : "Не удалось сохранить");
    } finally {
      setBusy(false);
    }
  }

  const typePill = (
        <span
          className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold ${
            VALUE_TYPE_CLASS[attribute.value_type]
          }`}
        >
          {valueTypeLabel(attribute.value_type)}
        </span>
  );
  const filterSwitch = (
        <button
          type="button"
          role="switch"
          aria-checked={attribute.is_filterable}
          aria-label={`Показывать «${attribute.name}» в фильтрах`}
          disabled={busy}
          onClick={() => void save({ is_filterable: !attribute.is_filterable })}
          className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors duration-base ease-settle focus:outline-none focus:ring-2 focus:ring-primary focus:ring-offset-1 disabled:opacity-50 ${
            attribute.is_filterable ? "bg-primary" : "bg-gray-200"
          }`}
        >
          <span
            className="inline-block size-4 rounded-full bg-white shadow transition-transform duration-base ease-settle"
            style={{ transform: `translateX(${attribute.is_filterable ? 20 : 4}px)` }}
          />
        </button>
  );
  const drawSelect = (
        <select
          value={attribute.filter_type}
          disabled={busy}
          aria-label={`Как рисовать «${attribute.name}»`}
          onChange={(event) => void save({ filter_type: event.target.value })}
          // `pr-8` — место под стрелку: её рисует фон из стилей форм, а `px-2.5`
          // снимал их правый отступ, и «checkbox» заезжал под неё.
          className="block rounded-lg border border-gray-200 bg-white py-1.5 pr-8 pl-2.5 text-sm text-gray-700 outline-none transition-colors focus:border-primary focus:ring-2 focus:ring-primary disabled:opacity-50"
        >
          {/* Значение из базы может не значиться в списке: справочник старше
              этого экрана. Показываем его как есть, иначе select молча подменил
              бы тип фильтра на первый из списка. */}
          {(FILTER_TYPES.includes(attribute.filter_type)
            ? FILTER_TYPES
            : [attribute.filter_type, ...FILTER_TYPES]
          ).map((type) => (
            <option key={type} value={type}>
              {type}
            </option>
          ))}
        </select>
  );
  const unitInput = (
        <input
          type="text"
          value={unit}
          maxLength={ATTRIBUTE_UNIT_MAX}
          disabled={busy || !numeric}
          aria-label={`Единица измерения «${attribute.name}»`}
          title={numeric ? undefined : "Единица бывает только у числовых характеристик"}
          placeholder={numeric ? "мм" : ""}
          onChange={(event) => setUnit(event.target.value)}
          onBlur={() => {
            const next = unit.trim();
            if (next === (attribute.unit ?? "")) return;
            void save({ unit: next || null });
          }}
          className="block w-24 rounded-lg border border-gray-200 bg-white px-2.5 py-1.5 text-sm text-gray-700 outline-none transition-colors placeholder:text-gray-400 focus:border-primary focus:ring-2 focus:ring-primary disabled:cursor-not-allowed disabled:opacity-40"
        />
  );

  if (card) {
    return (
      <div className={`rounded-xl border border-gray-100 bg-white p-4 shadow-sm ${busy ? "opacity-60" : ""}`}>
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="font-medium text-neutral-text">{attribute.name}</p>
            <div className="mt-1">{typePill}</div>
          </div>
          <label className="flex shrink-0 flex-col items-end gap-1 text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">
            В фильтрах
            {filterSwitch}
          </label>
        </div>
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">
            Как рисовать
            {drawSelect}
          </label>
          <label className="flex flex-col gap-1 text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">
            Единица
            {unitInput}
          </label>
        </div>
      </div>
    );
  }

  return (
    <tr className="border-b border-gray-50 transition-colors last:border-0 hover:bg-gray-50/60">
      <td className="px-6 py-3.5">
        <span className="font-medium text-neutral-text">{attribute.name}</span>
      </td>
      <td className="px-4 py-3.5">{typePill}</td>
      <td className="px-4 py-3.5 text-center">{filterSwitch}</td>
      <td className="px-4 py-3.5">{drawSelect}</td>
      <td className="px-4 py-3.5">{unitInput}</td>
    </tr>
  );
}
