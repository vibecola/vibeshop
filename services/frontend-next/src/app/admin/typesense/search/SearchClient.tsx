"use client";

import { Tabs } from "@/components/admin/Tabs";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AdminPage } from "@/components/admin/AdminPage";
import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { Icon } from "@/components/icons";
import { JsonEditor, JsonView, validateJson } from "@/components/ui/JsonView";
import { useToast } from "@/components/ui/Toast";
import { DASH, num, plural } from "@/lib/format";
import {
  fetchPresets,
  presetCollection,
  runAdminSearch,
  TYPESENSE_COLLECTIONS,
  typesenseCollectionLabel,
  type AdminSearch,
  type AdminSearchResult,
  type PresetRow,
} from "@/lib/typesense-admin";

import { ErrorBlock, GhostButton, IconButton, Toolbar } from "../_shared/ui";
import { SEARCH_DEBOUNCE_MS as DEBOUNCE_MS } from "@/lib/search-debounce";

/**
 * Песочница поиска Typesense.
 *
 * Главное правило экрана: «ничего не нашлось» и «запрос не выполнили» это
 * разные ответы, и второй не рисуется пустым списком. Отказов тут три вида, и
 * каждый показывается своим текстом: не удалось получить ключ или узел не
 * ответил (весь пакет), Typesense вернул отказ по одному запросу из пакета
 * (`error` внутри результата), и «найдено ноль» (это как раз ответ, а не
 * поломка). Число найденного, которого сервер не прислал, печатается прочерком:
 * ноль здесь означал бы «искали и не нашли».
 *
 * Поиск идёт прямо в Typesense админским ключом через общий
 * `lib/typesense.ts`: там кэш ключа и повтор со свежим на отказ. Пресеты при
 * этом читаются у api-server, потому что живут они в базе.
 *
 * Демонстрационных пресетов, которые старый скрипт подставлял при отказе api,
 * здесь нет. Показывать вымышленные настройки на экране, куда приходят
 * разбираться с настоящими, значит отправлять человека искать несуществующую
 * поломку.
 */


type Mode = "single" | "multi";
type View = "cards" | "json";
type Screen = "idle" | "loading" | "ready" | "error";

const MODE_TABS: { value: Mode; label: string }[] = [
  { value: "single", label: "Одна коллекция" },
  { value: "multi", label: "Несколько сразу" },
];

const VIEW_TABS: { value: View; label: string }[] = [
  { value: "cards", label: "Карточки" },
  { value: "json", label: "Ответ целиком" },
];

type Block = { id: number; collection: string; preset: string; q: string; overrides: string };

type Group = { collection: string; result: AdminSearchResult };

export function SearchClient({ initialPreset }: { initialPreset: string }) {
  const toast = useToast();

  const [mode, setMode] = useState<Mode>("single");
  const [view, setView] = useState<View>("cards");

  const [presets, setPresets] = useState<PresetRow[]>([]);
  const [presetsState, setPresetsState] = useState<Screen>("loading");
  const [presetsError, setPresetsError] = useState("");

  const [preset, setPreset] = useState(initialPreset);
  const [q, setQ] = useState("");
  const [overrides, setOverrides] = useState<Record<string, unknown> | null>(null);
  const [overridesOpen, setOverridesOpen] = useState(false);

  const [blocks, setBlocks] = useState<Block[]>([
    { id: 1, collection: "products", preset: "", q: "", overrides: "" },
    { id: 2, collection: "specialists", preset: "", q: "", overrides: "" },
  ]);
  const nextBlockId = useRef(3);

  const [screen, setScreen] = useState<Screen>("idle");
  const [searchError, setSearchError] = useState("");
  const [groups, setGroups] = useState<Group[]>([]);
  const [raw, setRaw] = useState<unknown>(null);

  // Номер последнего запроса: ответы приходят не по порядку набора, и старый
  // ответ, доехавший вторым, затёр бы свежий.
  const seq = useRef(0);

  const collection = useMemo(() => {
    const row = presets.find((item) => item.name === preset);
    return row ? presetCollection(row.value, row.name) : "";
  }, [presets, preset]);

  const loadPresets = useCallback(async () => {
    setPresetsState("loading");
    try {
      const rows = await fetchPresets();
      setPresets(rows);
      setPresetsState("ready");
      return rows;
    } catch (caught) {
      setPresetsError(
        caught instanceof Error ? caught.message : "Не удалось загрузить пресеты.",
      );
      setPresetsState("error");
      return null;
    }
  }, []);

  // Стартовый пресет: тот, что назвали в адресе, иначе первый с коллекцией
  // `products`, иначе первый, у которого коллекция вообще определилась.
  useEffect(() => {
    let alive = true;
    void loadPresets().then((rows) => {
      if (!alive || !rows) return;
      setPreset((current) => {
        if (current && rows.some((row) => row.name === current)) return current;
        const products = rows.find((row) => presetCollection(row.value, row.name) === "products");
        const any = rows.find((row) => presetCollection(row.value, row.name));
        return products?.name ?? any?.name ?? "";
      });
    });
    return () => {
      alive = false;
    };
  }, [loadPresets]);

  const run = useCallback(
    async (searches: AdminSearch[], labels: string[]) => {
      const token = ++seq.current;
      setScreen("loading");
      try {
        const results = await runAdminSearch(searches);
        if (token !== seq.current) return;
        setRaw(results);
        setGroups(
          results.map((result, index) => ({
            collection:
              labels[index] || result.request_params?.collection_name || `запрос ${index + 1}`,
            result,
          })),
        );
        setScreen("ready");
      } catch (caught) {
        if (token !== seq.current) return;
        setSearchError(
          caught instanceof Error ? caught.message : "Не удалось выполнить запрос.",
        );
        setScreen("error");
      }
    },
    [],
  );

  const runSingle = useCallback(() => {
    if (!collection) {
      setScreen("idle");
      return;
    }
    const search: AdminSearch = { collection, q: q.trim() || "*", ...(overrides ?? {}) };
    if (preset) search.preset = preset;
    if (!search.q) search.q = "*";
    void run([search], [collection]);
  }, [collection, q, overrides, preset, run]);

  // Поиск по мере набора. Цепочка таймеров, а не запрос на каждый символ:
  // Typesense отвечает быстро, но каждый лишний поход это лишний ключ и лишняя
  // строка в его логе.
  useEffect(() => {
    if (mode !== "single") return;
    const timer = setTimeout(runSingle, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [mode, runSingle]);

  const runMulti = () => {
    const searches: AdminSearch[] = [];
    const labels: string[] = [];
    for (let i = 0; i < blocks.length; i += 1) {
      const block = blocks[i];
      if (!block.collection) {
        toast(`Запрос ${i + 1}: выберите коллекцию.`, "error");
        return;
      }
      let extra: Record<string, unknown> = {};
      const text = block.overrides.trim();
      if (text && text !== "{}") {
        const parsed = validateJson(text);
        if (!parsed.ok) {
          toast(`Запрос ${i + 1}, JSON: ${parsed.message}`, "error");
          return;
        }
        if (!isPlainObject(parsed.value)) {
          toast(`Запрос ${i + 1}: ожидается объект с параметрами.`, "error");
          return;
        }
        extra = parsed.value;
      }
      const search: AdminSearch = { collection: block.collection, q: block.q.trim() || "*", ...extra };
      if (block.preset) search.preset = block.preset;
      if (!search.q) search.q = "*";
      searches.push(search);
      labels.push(block.collection);
    }
    void run(searches, labels);
  };

  const copyResponse = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(raw, null, 2));
      toast("Ответ скопирован");
    } catch {
      toast("Не удалось скопировать.", "error");
    }
  };

  const presetOptions = presets.map((row) => row.name);

  return (
    <AdminPage
      title="Песочница поиска"
      description="Проверка запроса прямо в Typesense: пресет, строка запроса и ответ как он есть."
      actions={<Tabs value={mode} options={MODE_TABS} onChange={setMode} ariaLabel="Режим поиска" />}
    >
      {presetsState === "error" ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          <span className="flex min-w-0 items-start gap-2">
            <Icon name="warning" className="mt-0.5 shrink-0 text-[18px]" />
            <span>Пресеты не загрузились: {presetsError} Без них поиск не знает коллекцию.</span>
          </span>
          <button
            type="button"
            onClick={() => void loadPresets()}
            className="shrink-0 text-sm font-bold text-amber-900 underline"
          >
            Попробовать снова
          </button>
        </div>
      ) : null}

      {mode === "single" ? (
        <Toolbar>
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <span className="relative min-w-0 flex-1">
              <Icon
                name="search"
                className="pointer-events-none absolute inset-y-0 left-3 my-auto text-[20px] text-gray-400"
              />
              <input
                type="search"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Строка запроса. Пусто значит показать всё."
                autoComplete="off"
                className="h-10 w-full rounded-lg border-none bg-[#f0f2f4] py-2 pl-10 pr-4 text-sm text-neutral-text placeholder-gray-500 transition-colors focus:bg-white focus:ring-2 focus:ring-primary"
              />
            </span>

            <select
              value={preset}
              onChange={(e) => setPreset(e.target.value)}
              disabled={presetsState !== "ready"}
              className="h-10 w-full min-w-0 rounded-lg border-none bg-[#f0f2f4] px-3 text-sm text-neutral-text transition-colors focus:bg-white focus:ring-2 focus:ring-primary disabled:opacity-60 sm:w-64"
            >
              <option value="">Выберите пресет</option>
              {presetOptions.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>

            <span className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-lg bg-gray-100 px-3 font-mono text-xs text-neutral-text-secondary">
              {collection ? typesenseCollectionLabel(collection) : DASH}
            </span>

            <span className="relative shrink-0">
              <GhostButton icon="tune" onClick={() => setOverridesOpen(true)}>
                Параметры
              </GhostButton>
              {overrides ? (
                <span className="absolute -right-1 -top-1 size-2.5 rounded-full bg-primary" />
              ) : null}
            </span>
          </div>
          <p className="text-xs text-neutral-text-secondary">
            Коллекция берётся из пресета: Typesense требует её там всегда. Параметры сверху
            ложатся поверх пресета и действуют только здесь.
          </p>
        </Toolbar>
      ) : (
        <Toolbar>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-neutral-text">Несколько запросов сразу</h2>
              <p className="mt-0.5 text-sm text-neutral-text-secondary">
                Уходят одним походом и возвращаются в том же порядке.
              </p>
            </div>
            {/* На телефоне пара не влезает в строку: главная во всю ширину и сверху. */}
            <div className="flex w-full flex-col-reverse gap-2 sm:w-auto sm:flex-row sm:items-center">
              <GhostButton
                icon="add"
                className="w-full sm:w-auto"
                onClick={() =>
                  setBlocks((prev) => [
                    ...prev,
                    {
                      id: nextBlockId.current++,
                      collection: TYPESENSE_COLLECTIONS[0].name,
                      preset: "",
                      q: "",
                      overrides: "",
                    },
                  ])
                }
              >
                Добавить запрос
              </GhostButton>
              <button
                type="button"
                onClick={runMulti}
                disabled={blocks.length === 0 || screen === "loading"}
                className="inline-flex h-11 w-full shrink-0 items-center justify-center gap-2 rounded-lg bg-primary px-5 text-sm font-bold text-white shadow-sm transition-colors hover:bg-primary-dark disabled:cursor-not-allowed disabled:opacity-40 sm:h-10 sm:w-auto"
              >
                <Icon name="play_arrow" className="text-[19px]" />
                {screen === "loading" ? "Ищем" : "Выполнить"}
              </button>
            </div>
          </div>

          <div className="grid gap-3 lg:grid-cols-2">
            {blocks.map((block, index) => (
              <MultiBlock
                key={block.id}
                index={index}
                block={block}
                presets={presetOptions}
                onChange={(patch) =>
                  setBlocks((prev) =>
                    prev.map((item) => (item.id === block.id ? { ...item, ...patch } : item)),
                  )
                }
                onRemove={() => setBlocks((prev) => prev.filter((item) => item.id !== block.id))}
                onFillFromPreset={() => {
                  const row = presets.find((item) => item.name === block.preset);
                  if (!row) {
                    toast("Сначала выберите пресет.", "error");
                    return;
                  }
                  setBlocks((prev) =>
                    prev.map((item) =>
                      item.id === block.id
                        ? { ...item, overrides: JSON.stringify(row.value, null, 2) }
                        : item,
                    ),
                  );
                }}
              />
            ))}
          </div>
        </Toolbar>
      )}

      <section className="flex flex-col gap-3 rounded-xl border border-neutral-border bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Summary groups={groups} ready={screen === "ready"} />
          {/* `min-w-0 grow` на телефоне: вкладки там во всю ширину, и без
              этого они выталкивали кнопку копирования за край экрана.
              `basis-56`, а не нулевая основа `flex-1`: с нулём блок не
              переносился под сводку, она забирала строку, и вкладки сжимались
              до нескольких пикселей — переключить вид было нечем. */}
          <div className="flex min-w-0 grow basis-56 items-center gap-2 md:flex-none">
            <Tabs value={view} options={VIEW_TABS} onChange={setView} ariaLabel="Вид ответа" />
            <IconButton
              icon="content_copy"
              label="Скопировать ответ"
              disabled={screen !== "ready"}
              onClick={() => void copyResponse()}
            />
          </div>
        </div>

        {screen === "idle" ? (
          <p className="rounded-lg border border-dashed border-neutral-border px-4 py-12 text-center text-sm text-neutral-text-secondary">
            {mode === "single"
              ? "Выберите пресет и начните набирать запрос. Ответ Typesense появится здесь."
              : "Заполните запросы и нажмите «Выполнить»."}
          </p>
        ) : null}

        {screen === "loading" ? (
          <p className="rounded-lg border border-dashed border-neutral-border px-4 py-12 text-center text-sm text-neutral-text-secondary">
            Спрашиваем Typesense.
          </p>
        ) : null}

        {screen === "error" ? (
          <ErrorBlock
            title="Запрос не выполнили"
            message={`${searchError} Это не «ничего не нашлось»: ответа от поиска не было вовсе.`}
            onRetry={mode === "single" ? runSingle : runMulti}
          />
        ) : null}

        {screen === "ready" && view === "cards" ? <Cards groups={groups} /> : null}
        {screen === "ready" && view === "json" ? <JsonView value={raw} /> : null}
      </section>

      <OverridesSheet
        open={overridesOpen}
        value={overrides}
        presetValue={presets.find((row) => row.name === preset)?.value ?? null}
        onClose={() => setOverridesOpen(false)}
        onApply={(next) => {
          setOverrides(next);
          setOverridesOpen(false);
        }}
      />
    </AdminPage>
  );
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Сводка над ответом.
 *
 * Складывать `found` по группам можно только там, где он приехал. Группа с
 * отказом числа не прислала, и подставить ей ноль значило бы уменьшить итог на
 * величину, которой никто не считал. Поэтому итог печатается прочерком, если
 * ни одна группа числа не дала.
 */
function Summary({ groups, ready }: { groups: Group[]; ready: boolean }) {
  if (!ready) {
    return <span className="text-sm font-bold text-neutral-text">Ответ</span>;
  }

  const counted = groups
    .map((group) => group.result.found)
    .filter((value): value is number => typeof value === "number");
  const times = groups
    .map((group) => group.result.search_time_ms)
    .filter((value): value is number => typeof value === "number");
  const total = counted.length ? counted.reduce((sum, value) => sum + value, 0) : null;

  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-neutral-text-secondary">
      <span className="inline-flex items-center gap-1.5">
        <Icon name="inventory_2" className="text-[17px] text-primary" />
        <b className="text-neutral-text">{total === null ? DASH : num(total)}</b> найдено
      </span>
      {groups.length > 1 ? (
        <span className="inline-flex items-center gap-1.5">
          <Icon name="grid_view" className="text-[17px]" />
          {plural(groups.length, "запрос", "запроса", "запросов")}
        </span>
      ) : null}
      {times.length ? (
        <span className="inline-flex items-center gap-1.5">
          <Icon name="schedule" className="text-[17px]" />
          {num(Math.max(...times))} мс
        </span>
      ) : null}
    </div>
  );
}

function Cards({ groups }: { groups: Group[] }) {
  return (
    <div className="flex flex-col gap-5">
      {groups.map((group, index) => {
        const hits = group.result.hits ?? [];
        return (
          <section key={`${group.collection}-${index}`}>
            {groups.length > 1 ? (
              <div className="mb-2 flex items-center gap-2">
                <Icon name="list" className="text-[18px] text-gray-400" />
                <h3 className="font-mono text-sm font-bold text-neutral-text">
                  {group.collection}
                </h3>
                <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-500">
                  {typeof group.result.found === "number"
                    ? `${num(group.result.found)} найдено`
                    : DASH}
                </span>
              </div>
            ) : null}

            {group.result.error ? (
              <p className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
                <Icon name="error" className="mt-0.5 shrink-0 text-[18px]" />
                <span>
                  Typesense отказал по этому запросу: {group.result.error} Список пуст не потому,
                  что нечего показать.
                </span>
              </p>
            ) : hits.length === 0 ? (
              <p className="rounded-lg border border-dashed border-neutral-border px-4 py-8 text-center text-sm text-neutral-text-secondary">
                Ничего не нашлось. Запрос выполнен, подходящих документов нет.
              </p>
            ) : (
              <div className="flex flex-col gap-2">
                {hits.map((hit, hitIndex) => (
                  <HitCard key={hitIndex} hit={hit} />
                ))}
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}

const TITLE_FIELDS = ["name", "title", "full_name"];
const FIELDS_SHOWN = 8;

function HitCard({ hit }: { hit: { document?: Record<string, unknown>; text_match?: number } }) {
  const doc = hit.document ?? {};
  const title =
    TITLE_FIELDS.map((field) => doc[field]).find((value) => typeof value === "string" && value) ??
    (doc.id != null ? String(doc.id) : "Без названия");

  const fields = Object.entries(doc)
    .filter(([key]) => !TITLE_FIELDS.includes(key))
    .slice(0, FIELDS_SHOWN);

  return (
    <article className="rounded-lg border border-neutral-border bg-white p-3 shadow-sm">
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <h4 className="truncate text-sm font-bold text-neutral-text">{String(title)}</h4>
        {typeof hit.text_match === "number" ? (
          <span
            title="Оценка совпадения, которую посчитал Typesense"
            className="shrink-0 rounded bg-primary/10 px-1.5 py-0.5 font-mono text-[10px] text-primary"
          >
            {hit.text_match}
          </span>
        ) : null}
      </div>
      <div className="grid grid-cols-1 gap-x-4 gap-y-0.5 sm:grid-cols-2">
        {fields.map(([key, value]) => (
          <div key={key} className="flex min-w-0 gap-1.5">
            <span className="shrink-0 font-mono text-xs text-gray-400">{key}:</span>
            <span className="truncate text-xs text-neutral-text">
              {typeof value === "object" && value !== null ? JSON.stringify(value) : String(value)}
            </span>
          </div>
        ))}
      </div>
    </article>
  );
}

function MultiBlock({
  index,
  block,
  presets,
  onChange,
  onRemove,
  onFillFromPreset,
}: {
  index: number;
  block: Block;
  presets: string[];
  onChange: (patch: Partial<Block>) => void;
  onRemove: () => void;
  onFillFromPreset: () => void;
}) {
  return (
    <div className="rounded-lg border border-neutral-border bg-[#f8fafc] p-3">
      <div className="mb-2 flex items-center gap-2">
        <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-primary/10 text-xs font-bold text-primary">
          {index + 1}
        </span>
        <select
          value={block.collection}
          onChange={(e) => onChange({ collection: e.target.value })}
          className="block min-h-11 w-full rounded-md border-none bg-white px-2.5 py-1.5 text-xs text-neutral-text ring-1 ring-neutral-border transition-colors focus:ring-2 focus:ring-primary md:min-h-0"
        >
          {TYPESENSE_COLLECTIONS.map((item) => (
            <option key={item.name} value={item.name}>
              {item.label}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={onRemove}
          aria-label={`Убрать запрос ${index + 1}`}
          className="flex size-10 shrink-0 items-center justify-center rounded-md text-gray-400 transition-colors hover:bg-red-50 hover:text-red-600 md:size-7"
        >
          <Icon name="close" className="text-[17px]" />
        </button>
      </div>

      <div className="mb-2 flex items-center gap-2">
        <select
          value={block.preset}
          onChange={(e) => onChange({ preset: e.target.value })}
          className="block min-h-11 w-full rounded-md border-none bg-white px-2.5 py-1.5 text-xs text-neutral-text ring-1 ring-neutral-border transition-colors focus:ring-2 focus:ring-primary md:min-h-0"
        >
          <option value="">Без пресета</option>
          {presets.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={onFillFromPreset}
          title="Подставить параметры пресета в поле ниже"
          aria-label="Подставить параметры пресета"
          className="flex size-10 shrink-0 items-center justify-center rounded-md text-gray-400 ring-1 ring-neutral-border transition-colors hover:text-primary md:size-7"
        >
          <Icon name="arrow_downward" className="text-[16px]" />
        </button>
      </div>

      <input
        value={block.q}
        onChange={(e) => onChange({ q: e.target.value })}
        placeholder="Строка запроса. Пусто значит показать всё."
        autoComplete="off"
        className="mb-2 block min-h-11 w-full rounded-md border-none bg-white px-2.5 py-1.5 text-xs text-neutral-text ring-1 ring-neutral-border transition-colors focus:ring-2 focus:ring-primary md:min-h-0"
      />

      <JsonEditor
        value={block.overrides}
        onChange={(next) => onChange({ overrides: next })}
        placeholder='{ "per_page": 5 }'
        minHeight={90}
      />
    </div>
  );
}

/**
 * Параметры поверх пресета.
 *
 * Пустой редактор означает «параметров нет», а не пустой объект: иначе первый
 * же заход в эту шторку молча приписывал бы к запросу `{}` и зажигал отметку о
 * правках там, где правок нет.
 */
function OverridesSheet({
  open,
  value,
  presetValue,
  onClose,
  onApply,
}: {
  open: boolean;
  value: Record<string, unknown> | null;
  presetValue: Record<string, unknown> | null;
  onClose: () => void;
  onApply: (value: Record<string, unknown> | null) => void;
}) {
  const [text, setText] = useState("");
  const [problem, setProblem] = useState<{ message: string; line: number | null } | null>(null);

  useEffect(() => {
    if (!open) return;
    setText(value ? JSON.stringify(value, null, 2) : "");
    setProblem(null);
  }, [open, value]);

  const apply = () => {
    if (!text.trim()) {
      onApply(null);
      return;
    }
    const parsed = validateJson(text);
    if (!parsed.ok) {
      setProblem({ message: parsed.message, line: parsed.line });
      return;
    }
    if (!isPlainObject(parsed.value)) {
      setProblem({ message: "Ожидается объект с параметрами.", line: null });
      return;
    }
    onApply(parsed.value);
  };

  return (
    <BottomSheet
      open={open}
      onClose={onClose}
      wide
      title="Параметры поверх пресета"
      subtitle="Действуют только в песочнице, пресет они не меняют"
      footer={
        <div className="flex gap-2.5">
          <button
            type="button"
            onClick={() => onApply(null)}
            className="h-11 flex-1 rounded-lg border border-neutral-border text-sm font-bold text-neutral-text transition-colors hover:bg-gray-50"
          >
            Убрать все
          </button>
          <button
            type="button"
            onClick={apply}
            className="h-11 flex-1 rounded-lg bg-primary text-sm font-bold text-white transition-colors hover:bg-primary-dark"
          >
            Применить
          </button>
        </div>
      }
    >
      <div className="flex flex-col gap-3 px-1 pb-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm text-neutral-text-secondary">
            Эти поля лягут поверх полей пресета.
          </p>
          <button
            type="button"
            disabled={!presetValue}
            onClick={() => {
              setText(JSON.stringify(presetValue, null, 2));
              setProblem(null);
            }}
            className="rounded-md px-2 py-1 text-xs font-semibold text-primary transition-colors hover:bg-blue-50 disabled:opacity-40"
          >
            Подставить из пресета
          </button>
        </div>

        <JsonEditor
          value={text}
          onChange={(next) => {
            setText(next);
            setProblem(null);
          }}
          placeholder={'{\n  "per_page": 12,\n  "filter_by": "is_public:true"\n}'}
          minHeight={240}
          errorLine={problem?.line ?? null}
          invalid={problem !== null}
        />

        {problem ? (
          <p className="flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2.5 text-sm text-red-700">
            <Icon name="error" className="mt-0.5 shrink-0 text-[18px]" />
            <span>
              {problem.line !== null ? `Строка ${problem.line}: ` : ""}
              {problem.message}
            </span>
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );
}
