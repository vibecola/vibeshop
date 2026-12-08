"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { searchAll, type BranchHit, type Facet, type TypesenseBranch } from "@/lib/app-search";
import { DASH, num } from "@/lib/format";

import { secondaryBranch, type SecondaryKind } from "./branches";
import { SecondaryCard } from "./cards";
import { RequestLog } from "./RequestLog";

/**
 * Вкладки «Компании», «Специалисты», «Проекты»: одна ветка `POST /api/search`,
 * страницами по 20, как листает приложение. Повторы по `id` обводятся красным.
 *
 * У ошибки два уровня, и экран их различает: весь запрос (422, 429, сеть) и
 * одна ветка — сервер отвечает 200, а на месте ветки лежит `{code: 503}`.
 */

const PER_PAGE = 20;

const NOTES: Record<SecondaryKind, string> = {
  companies:
    "Сначала компании, совпавшие по названию (опечатки не прощаются, начало слова работает), затем те, у кого по запросу нашлись товары: по названию товара или категории. Совпадение считается, только если слово товара начинается как слово запроса: обрубок основы («ванна» → ламинат «Ван Грей»), префикс по нему («Ваниль») и синоним («стул» → «Кресла») продавца в выдачу не приводят. Среди продавцов выше тот, у кого запрос совпал с названием категории, потом тот, у кого совпадение точнее, потом тот, у кого таких товаров больше. Под продавцом — до трёх найденных товаров: это и есть ответ, почему он в выдаче.",
  specialists:
    "Пресет приложения, но без опечаток: с ними «стул» находил людей по словам «студия» и «стиль». Город приложения действует: свои специалисты и работающие по всей России.",
  projects: "Пресет приложения как есть, только опубликованные. Город на проекты не действует.",
};

const EMPTY_TEXT: Record<SecondaryKind, string> = {
  companies: "Ни по названию, ни по товарам компаний не нашлось.",
  specialists: "Специалистов не нашлось.",
  projects: "Проектов не нашлось.",
};

type Card = { hit: BranchHit; dupe: boolean };

type State = { cards: Card[]; page: number; found: number | null; exhausted: boolean; dupes: number };

const EMPTY: State = { cards: [], page: 0, found: null, exhausted: false, dupes: 0 };

type LogRow = { n: number; page: number; status: string; ok: boolean; ms: number; items: number; found: string };

type Failure = { status: string; detail: string };

export function SecondaryTab({ kind, q, cityId }: { kind: SecondaryKind; q: string; cityId: string }) {
  const [companiesInCity, setCompaniesInCity] = useState(false);
  const [state, setState] = useState<State>(EMPTY);
  const [facets, setFacets] = useState<Facet[] | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [loading, setLoading] = useState(false);
  const [log, setLog] = useState<LogRow[]>([]);
  const [lastBranch, setLastBranch] = useState<TypesenseBranch | null>(null);

  const stateRef = useRef<State>(EMPTY);
  const busy = useRef(false);
  const generation = useRef(0);
  const requestNo = useRef(0);
  const controller = useRef<AbortController | null>(null);

  const options = useMemo(() => ({ cityId, companiesInCity }), [cityId, companiesInCity]);

  const commit = (next: State) => {
    stateRef.current = next;
    setState(next);
  };

  const load = useCallback(
    async (fresh: boolean) => {
      const current = stateRef.current;
      if (fresh) {
        generation.current += 1;
        controller.current?.abort();
        requestNo.current = 0;
        commit(EMPTY);
        setFacets(null);
        setLog([]);
      } else if (busy.current || current.page === 0 || current.exhausted) {
        return;
      }
      const gen = generation.current;
      const base = fresh ? EMPTY : current;
      const page = base.page + 1;
      const branch = secondaryBranch(kind, q, { ...options, page, perPage: PER_PAGE, facets: page === 1 });
      const abort = new AbortController();
      controller.current = abort;

      setFailure(null);
      setLastBranch(branch);
      busy.current = true;
      setLoading(true);
      const started = performance.now();
      const n = ++requestNo.current;

      let result;
      try {
        result = await searchAll([branch], abort.signal);
      } catch {
        // Отменили сами: новый поиск уже начат и сам снимет флаги.
        return;
      }
      if (gen !== generation.current) return;
      busy.current = false;
      setLoading(false);
      const ms = Math.round(performance.now() - started);

      const fail = (status: string, detail: string) => {
        setLog((prev) => [{ n, page, status, ok: false, ms, items: 0, found: DASH }, ...prev]);
        setFailure({ status, detail });
      };
      if (!result.ok) return fail(String(result.status ?? "сеть"), result.detail);
      const answer = result.results[0];
      if (!answer) return fail("200", "В ответе нет ни одной ветки.");
      if (!answer.ok) return fail(`200, ветка ${answer.code}`, answer.error);

      const seen = new Set(base.cards.map((card) => String(card.hit.document.id)));
      const cards = [...base.cards];
      let dupes = base.dupes;
      for (const hit of answer.hits) {
        const id = String(hit.document.id);
        const dupe = seen.has(id);
        if (dupe) dupes += 1;
        else seen.add(id);
        cards.push({ hit, dupe });
      }
      commit({
        cards,
        page,
        found: answer.found,
        exhausted: answer.hits.length === 0 || page * PER_PAGE >= answer.found,
        dupes,
      });
      if (page === 1) setFacets(answer.facets);
      setLog((prev) => [
        { n, page, status: "200", ok: true, ms, items: answer.hits.length, found: num(answer.found) },
        ...prev,
      ]);
    },
    [kind, q, options],
  );

  useEffect(() => {
    void load(true);
  }, [load]);

  useEffect(() => () => controller.current?.abort(), []);

  const hasMore = state.page > 0 && !state.exhausted;

  return (
    <>
      {kind === "companies" ? (
        <label
          className={`flex min-h-11 items-start gap-2.5 text-sm text-neutral-text-secondary ${cityId ? "" : "opacity-50"}`}
        >
          <input
            type="checkbox"
            checked={companiesInCity}
            disabled={!cityId}
            onChange={(event) => setCompaniesInCity(event.target.checked)}
            className="mt-0.5 size-5 shrink-0 accent-primary md:mt-0 md:size-auto"
          />
          Только компании, работающие в выбранном городе: свои и по всей России (выпущенные сборки
          город к компаниям не применяют)
        </label>
      ) : null}

      <div className="flex flex-wrap gap-x-5 gap-y-1 text-[13px] text-neutral-text-secondary">
        <span>
          Найдено{" "}
          <b className="font-semibold text-neutral-text tabular-nums">
            {state.found === null ? DASH : num(state.found)}
          </b>
        </span>
        <span>
          Показано <b className="font-semibold text-neutral-text tabular-nums">{state.cards.length}</b>
        </span>
        {state.dupes > 0 ? <span className="font-bold text-red-600">Повторов: {state.dupes}</span> : null}
      </div>

      {facets?.length ? (
        <details className="text-[13px] text-neutral-text-secondary">
          <summary className="cursor-pointer font-semibold">Фасеты первой страницы</summary>
          <div className="mt-2 flex flex-col gap-2">
            {facets.map((facet) => (
              <p key={facet.field_name} className="leading-relaxed">
                <span className="font-semibold text-neutral-text">{facet.field_name}:</span>{" "}
                {facet.counts.map((row) => `${row.value} (${num(row.count)})`).join(", ") || DASH}
              </p>
            ))}
          </div>
        </details>
      ) : null}

      {failure ? (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <span className="font-bold">{failure.status}</span>
          <span className="min-w-0 break-words">{failure.detail}</span>
          <button
            type="button"
            onClick={() => void load(state.page === 0)}
            className="ml-auto inline-flex h-9 items-center rounded-lg border border-red-200 bg-white px-3 font-bold text-red-700 hover:bg-red-100"
          >
            Повторить
          </button>
        </div>
      ) : null}

      {state.cards.length > 0 ? (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-3 sm:grid-cols-[repeat(auto-fill,minmax(280px,1fr))]">
          {state.cards.map((card, index) => (
            <SecondaryCard
              key={`${String(card.hit.document.id)}-${index}`}
              kind={kind}
              hit={card.hit}
              position={index + 1}
              dupe={card.dupe}
            />
          ))}
        </div>
      ) : null}

      <div className="text-sm text-neutral-text-secondary">
        {loading ? (
          "Ищем…"
        ) : hasMore && !failure ? (
          <button
            type="button"
            onClick={() => void load(false)}
            className="inline-flex h-11 items-center gap-2 rounded-lg border border-neutral-border bg-white px-5 text-sm font-bold text-neutral-text shadow-sm transition-colors hover:bg-gray-50"
          >
            Показать ещё
          </button>
        ) : state.page > 0 && !failure ? (
          state.cards.length > 0 ? (
            "Выдача кончилась."
          ) : (
            EMPTY_TEXT[kind]
          )
        ) : null}
      </div>

      <RequestLog rows={log} />

      {lastBranch ? (
        <details className="text-xs text-neutral-text-secondary">
          <summary className="cursor-pointer font-semibold">Последний запрос</summary>
          <pre className="mt-2 max-h-80 overflow-auto rounded-lg bg-gray-900 p-2.5 text-[11px] text-gray-200">
            {`POST /api/v1/search\n${JSON.stringify({ searches: [lastBranch] }, null, 2)}`}
          </pre>
        </details>
      ) : null}

      <p className="max-w-3xl text-[13px] leading-relaxed text-neutral-text-secondary">{NOTES[kind]}</p>
    </>
  );
}
