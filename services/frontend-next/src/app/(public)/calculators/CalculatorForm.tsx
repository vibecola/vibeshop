"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";

import {
  CALCULATOR_PARAMS,
  calculatorPath,
  describeInput,
  fmtNumber,
  evaluate,
  parseCalculatorQuery,
  parseDims,
  type CalculatorKind,
} from "@/lib/calculators";
import { trackEvent } from "@/lib/umami";

import { CalculatorResult } from "./CalculatorResult";

/**
 * Форма калькулятора.
 *
 * Состояние — строки параметров адреса, ровно те, что читают страница на
 * сервере и API (`parseCalculatorQuery`). Поэтому адрес после ввода — это
 * готовая ссылка на тот же расчёт: её можно отправить мастеру или открыть
 * ИИ-ассистентом, и он увидит тот же ответ.
 *
 * Ничего не подставляется молча. Пустой размер рулона, упаковки или расход —
 * не «типичное значение», а ответ в квадратных метрах, как в приложении без
 * товара; пустая высота — 2,7 м, и это написано под ответом. Подсказки-кнопки
 * с ходовыми размерами заполняют поле только по нажатию. Поле с ошибкой
 * подсвечено и подписано, и расчёт до исправления не показывается: ответ по
 * чужим цифрам хуже, чем никакого.
 */

type Values = Record<string, string>;

const ROOM_DIM_KEYS = ["length", "width"];
const ROOM_AREA_KEYS = ["area", "perimeter"];
/** Допущения, которых не видно в форме. Выбранный по умолчанию переключатель виден и так. */
const HIDDEN_DEFAULTS = new Set(["height", "openings"]);

const ROLL_PRESETS = [
  { label: "0,53 × 10,05 м", width: "0,53", length: "10,05" },
  { label: "1,06 × 10,05 м", width: "1,06", length: "10,05" },
  { label: "1,06 × 25 м", width: "1,06", length: "25" },
];

/** Десятичная запятая в поле — привычно, в ссылке — `%2C`: в адрес пишем точку. */
const forUrl = (value: string) => value.replace(/(\d),(\d)/g, "$1.$2");

function initialRoll(values: Values): { width: string; length: string } {
  const dims = values.roll ? parseDims(values.roll) : null;
  if (!dims || dims.length !== 2) return { width: "", length: "" };
  const text = (value: number) => fmtNumber(value, 3);
  return { width: text(Math.min(...dims)), length: text(Math.max(...dims)) };
}

export function CalculatorForm({
  kind,
  initial,
  appUrl,
}: {
  kind: CalculatorKind;
  initial: Values;
  appUrl: string;
}) {
  const [values, setValues] = useState<Values>(initial);
  const [roomMode, setRoomMode] = useState<"dims" | "area">(
    initial.area || (initial.perimeter && !initial.length) ? "area" : "dims",
  );
  const [roll, setRoll] = useState(() => initialRoll(initial));
  const tracked = useRef(false);
  const touchedByUser = useRef(false);

  const query = useMemo(() => {
    const result: Values = {};
    const dropped = new Set(roomMode === "dims" ? ROOM_AREA_KEYS : ROOM_DIM_KEYS);
    for (const [key, value] of Object.entries(values)) {
      if (dropped.has(key) || key === "roll" || !value.trim()) continue;
      result[key] = value.trim();
    }
    if (kind === "wallpaper") {
      const width = roll.width.trim();
      const length = roll.length.trim();
      // Половина размера — ещё не размер: ответ остаётся в м², а поле не
      // краснеет, пока человек не дошёл до второго.
      if (width && length) result.roll = `${width}x${length}`;
    }
    return result;
  }, [values, roomMode, roll, kind]);

  const parsed = useMemo(() => parseCalculatorQuery(kind, query), [kind, query]);
  const outcome = useMemo(() => evaluate(parsed), [parsed]);
  const labels = useMemo(
    () => Object.fromEntries(CALCULATOR_PARAMS[kind].map((spec) => [spec.name, spec.label])),
    [kind],
  );

  // Адрес повторяет форму: ссылкой можно поделиться, и по ней откроется тот же
  // расчёт. replaceState, а не навигация: страница не перезапрашивается.
  useEffect(() => {
    if (!touchedByUser.current) return;
    const timer = window.setTimeout(() => {
      // Путём (`/calculators/tile/4/3/…`): такую ссылку откроют и читалки,
      // которые отбрасывают `?`. Метки и прочее чужое из адреса не переносим.
      const params = Object.fromEntries(Object.entries(query).map(([key, value]) => [key, forUrl(value)]));
      window.history.replaceState(window.history.state, "", calculatorPath(kind, params));
    }, 400);
    return () => window.clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    if (!touchedByUser.current || tracked.current || !outcome.ok) return;
    tracked.current = true;
    trackEvent("web_calculator_used", { calculator: kind, mode: outcome.mode });
  }, [outcome, kind]);

  const touch = () => {
    touchedByUser.current = true;
  };
  const set = (name: string) => (value: string) => {
    touch();
    setValues((current) => ({ ...current, [name]: value }));
  };
  const value = (name: string) => values[name] ?? "";
  const error = (name: string) => parsed.errors[name];

  const surface = value("surface");
  const needsWalls =
    kind === "wallpaper" ||
    (kind === "tile" && surface === "walls") ||
    (kind === "paint" && (surface || "walls") === "walls");

  const field = (
    name: string,
    props: {
      suffix?: string;
      placeholder?: string;
      hint?: string;
      integer?: boolean;
      text?: boolean;
      label?: string;
    },
  ) => (
    <Field
      label={props.label ?? labels[name] ?? name}
      suffix={props.suffix}
      placeholder={props.placeholder}
      hint={props.hint}
      inputMode={props.text ? "text" : props.integer ? "numeric" : "decimal"}
      error={error(name)}
      value={value(name)}
      onChange={set(name)}
    />
  );

  // На телефоне ответ под формой, далеко от поля, которое правят. Плашка с
  // ответом держится внизу, пока сам ответ не на экране.
  const resultRef = useRef<HTMLElement>(null);
  const [resultVisible, setResultVisible] = useState(true);
  useEffect(() => {
    const node = resultRef.current;
    if (!node || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(([entry]) => setResultVisible(entry.isIntersecting), {
      threshold: 0.15,
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const visibleAssumptions = parsed.assumptions
    .filter((item) => HIDDEN_DEFAULTS.has(item.param))
    .map((item) => item.text);

  return (
    <div className="grid gap-6 rounded-2xl border border-neutral-border bg-white p-5 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] md:gap-8 md:p-7">
      <form
        className="flex min-w-0 flex-col gap-5"
        aria-label="Данные для расчёта"
        onSubmit={(event) => event.preventDefault()}
      >
        <fieldset className="flex flex-col gap-3">
          <legend className="mb-2 text-base font-bold">Комната</legend>
          <Segmented
            label="Как задать комнату"
            value={roomMode}
            options={[
              { value: "dims", label: "Длина и ширина" },
              { value: "area", label: "Площадь" },
            ]}
            onChange={(next) => {
              touch();
              setRoomMode(next as "dims" | "area");
            }}
          />
          <div className="grid grid-cols-2 gap-3">
            {roomMode === "dims" ? (
              <>
                {field("length", { suffix: "м", placeholder: "4" })}
                {field("width", { suffix: "м", placeholder: "3" })}
              </>
            ) : (
              <>
                {field("area", { suffix: "м²", placeholder: "18" })}
                {needsWalls &&
                  field("perimeter", { suffix: "м", placeholder: "17", hint: "сумма длин всех стен" })}
              </>
            )}
            {needsWalls && field("height", { suffix: "м", placeholder: "2,7", hint: "если пусто, 2,7 м" })}
          </div>
        </fieldset>

        {needsWalls && (
          <fieldset className="flex flex-col gap-3">
            <legend className="mb-2 text-base font-bold">Двери и окна</legend>
            <div className="grid grid-cols-2 gap-3">
              {field("doors", { label: "Дверей 0,9 × 2,1 м", placeholder: "0", integer: true })}
              {field("windows", { label: "Окон 1,4 × 1,5 м", placeholder: "0", integer: true })}
            </div>
            {field("openings", {
              label: "Другие проёмы, м",
              placeholder: "2,4x2,1; 0,8x2x2",
              hint: "ширина x высота x штук, через «;»",
              text: true,
            })}
          </fieldset>
        )}

        {kind === "wallpaper" && (
          <fieldset className="flex flex-col gap-3">
            <legend className="mb-2 text-base font-bold">Рулон</legend>
            <div className="grid grid-cols-2 gap-3">
              <Field
                label="Ширина рулона"
                suffix="м"
                placeholder="1,06"
                inputMode="decimal"
                error={error("roll")}
                value={roll.width}
                onChange={(width) => {
                  touch();
                  setRoll((current) => ({ ...current, width }));
                }}
              />
              <Field
                label="Длина рулона"
                suffix="м"
                placeholder="10,05"
                inputMode="decimal"
                value={roll.length}
                onChange={(length) => {
                  touch();
                  setRoll((current) => ({ ...current, length }));
                }}
              />
            </div>
            <div className="flex flex-wrap gap-2" role="group" aria-label="Ходовые размеры рулона">
              {ROLL_PRESETS.map((preset) => {
                const selected = roll.width === preset.width && roll.length === preset.length;
                return (
                  <button
                    key={preset.label}
                    type="button"
                    aria-pressed={selected}
                    className={`min-h-9 rounded-full border px-3 text-sm font-bold transition-colors ${
                      selected
                        ? "border-primary bg-[#f3faf6] text-primary"
                        : "border-neutral-border hover:border-primary hover:text-primary"
                    }`}
                    onClick={() => {
                      touch();
                      setRoll({ width: preset.width, length: preset.length });
                    }}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
            <div className="grid grid-cols-2 gap-3">
              {field("rapport", {
                suffix: "см",
                placeholder: "64",
                hint: "как на этикетке: 64 или 64/32; 0, если без рисунка",
                text: true,
              })}
              {field("shift", { suffix: "см", placeholder: "0", hint: "второе число на этикетке" })}
            </div>
          </fieldset>
        )}

        {(kind === "tile" || kind === "floor") && (
          <fieldset className="flex flex-col gap-3">
            <legend className="mb-2 text-base font-bold">{kind === "tile" ? "Плитка" : "Покрытие"}</legend>
            {kind === "tile" && (
              <Segmented
                label="Что облицовываем"
                value={surface || "floor"}
                options={[
                  { value: "floor", label: "Пол" },
                  { value: "walls", label: "Стены" },
                ]}
                onChange={set("surface")}
              />
            )}
            <Segmented
              label="Способ укладки"
              value={value("pattern") || "straight"}
              options={[
                { value: "straight", label: "Прямая" },
                { value: "diagonal", label: "Диагональ" },
                { value: "herringbone", label: "Ёлочка" },
              ]}
              onChange={set("pattern")}
            />
            <div className="grid grid-cols-2 gap-3">
              {field("pack_area", {
                suffix: "м²",
                placeholder: kind === "tile" ? "1,44" : "1,96",
                hint: "напечатано на коробке",
              })}
              {field("waste", {
                suffix: "%",
                placeholder: kind === "tile" ? "10" : "5",
                hint: "если пусто, по укладке",
              })}
            </div>
          </fieldset>
        )}

        {kind === "paint" && (
          <fieldset className="flex flex-col gap-3">
            <legend className="mb-2 text-base font-bold">Краска</legend>
            <Segmented
              label="Что красим"
              value={surface || "walls"}
              options={[
                { value: "walls", label: "Стены" },
                { value: "ceiling", label: "Потолок" },
                { value: "floor", label: "Пол" },
              ]}
              onChange={set("surface")}
            />
            <Segmented
              label="Слоёв"
              value={value("layers") || "2"}
              options={[
                { value: "1", label: "1 слой" },
                { value: "2", label: "2 слоя" },
                { value: "3", label: "3 слоя" },
              ]}
              onChange={set("layers")}
            />
            <div className="grid grid-cols-2 gap-3">
              {field("coverage", {
                suffix: "м²/л",
                placeholder: "8–11",
                hint: "с этикетки, можно диапазоном",
                text: true,
              })}
              {field("can", { suffix: "л", placeholder: "9" })}
            </div>
          </fieldset>
        )}
      </form>

      {!resultVisible && touchedByUser.current && (
        <button
          type="button"
          className="fixed inset-x-4 bottom-4 z-30 flex min-h-12 items-center justify-between gap-3 rounded-2xl bg-neutral-text px-4 text-left text-white shadow-lg md:hidden"
          onClick={() => resultRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })}
        >
          <span className="min-w-0 truncate text-[15px] font-bold">
            {outcome.ok ? outcome.summary : outcome.blocker === "invalidInput" ? "Исправьте поле с ошибкой" : "Нужны размеры комнаты"}
          </span>
          <span className="shrink-0 text-sm text-white/80">Как посчитано ↓</span>
        </button>
      )}

      <section
        ref={resultRef}
        aria-label="Результат"
        aria-live="polite"
        className="flex min-w-0 scroll-mt-24 flex-col gap-5"
      >
        <CalculatorResult
          outcome={outcome}
          inputSummary={parsed.touched ? describeInput(parsed) : ""}
          assumptions={visibleAssumptions}
          errorLabels={Object.keys(parsed.errors).map((name) => labels[name] ?? name)}
        />
        <a
          href={appUrl}
          className="inline-flex min-h-12 items-center justify-center rounded-xl bg-primary px-5 text-center text-[15px] font-bold text-white hover:bg-primary-dark"
          onClick={() => trackEvent("feature_cta_click", { feature: "calculators", calculator: kind })}
        >
          Сохранить комнату и подобрать товар в приложении
        </a>
      </section>
    </div>
  );
}

function Segmented({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: Array<{ value: string; label: string }>;
  onChange: (value: string) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex rounded-xl bg-[#f1f3f5] p-1">
      {options.map((option) => {
        const selected = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={selected}
            className={`min-h-10 flex-1 rounded-lg px-2 text-sm font-bold transition-colors ${
              selected ? "bg-white text-primary shadow-sm" : "text-neutral-text-secondary"
            }`}
            onClick={() => onChange(option.value)}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

/**
 * Поле ввода. Подпись — `<label for>`, а единица, подсказка и ошибка — через
 * `aria-describedby`: тогда поле называется «Длина», а не «Длина м если пусто…»,
 * и его находят и экранный диктор, и агент, который ходит по дереву доступности.
 */
function Field({
  label,
  suffix,
  placeholder,
  hint,
  error,
  inputMode,
  value,
  onChange,
}: {
  label: string;
  suffix?: string;
  placeholder?: string;
  hint?: string;
  error?: string;
  inputMode: "text" | "numeric" | "decimal";
  value: string;
  onChange: (value: string) => void;
}) {
  const id = useId();
  const described = [suffix && `${id}-unit`, error && `${id}-error`, hint && `${id}-hint`]
    .filter(Boolean)
    .join(" ");
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-sm font-bold">
        {label}
      </label>
      <span
        className={`flex items-center rounded-xl border bg-white ${
          error ? "border-[#d9480f]" : "border-neutral-border focus-within:border-primary"
        }`}
      >
        <input
          id={id}
          className="min-h-11 w-full min-w-0 rounded-xl border-0 bg-transparent px-3 text-base focus:ring-0"
          inputMode={inputMode}
          autoComplete="off"
          placeholder={placeholder}
          aria-invalid={error ? true : undefined}
          aria-describedby={described || undefined}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
        {suffix && (
          <span id={`${id}-unit`} className="shrink-0 pr-3 text-sm text-neutral-text-secondary">
            {suffix}
          </span>
        )}
      </span>
      {error ? (
        <span id={`${id}-error`} className="text-xs font-bold text-[#c2410c]">
          {error}
        </span>
      ) : null}
      {hint && (
        <span id={`${id}-hint`} className="text-xs text-neutral-text-secondary">
          {hint}
        </span>
      )}
    </div>
  );
}
