"use client";

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";

import { Icon, type IconName } from "@/components/icons";
import {
  fetchActivitySubjects,
  formatMoscow,
  type ActivitySubject,
  type ActivitySubjects,
} from "@/lib/activity";
import { plural } from "@/lib/format";

import { popoverMotion, POPOVER_SURFACE, useDismiss } from "@/components/admin/popover";

/**
 * Поиск «чью историю смотреть»: компания, специалист или администратор.
 *
 * Выбор компании и специалиста ставит отбор по владельцу (что происходило с их
 * объектами), выбор администратора — по автору (что он делал сам). Эту
 * разницу подсказка внизу списка называет словами: иначе «история админа» и
 * «история компании» читались бы одинаково.
 *
 * Задержка перед запросом та же, что у поиска на экране приоритетов: ввод
 * по буквам не должен гонять запрос на каждую.
 *
 * Вид и движение списка — общие для всех окон экрана (`popover.ts`). Прежние
 * результаты остаются на экране, пока идёт новый запрос, только
 * приглушёнными: список, который на каждую букву сменяется надписью «Ищем…»,
 * мигает.
 */

const DELAY_MS = 280;
const MIN_LENGTH = 2;

const GROUPS: {
  key: keyof ActivitySubjects;
  title: string;
  icon: IconName;
  action: string;
}[] = [
  { key: "companies", title: "Компании", icon: "storefront", action: "История компании" },
  { key: "specialists", title: "Специалисты", icon: "engineering", action: "История специалиста" },
  { key: "admins", title: "Администраторы", icon: "admin_panel_settings", action: "Его действия" },
];

type State = "idle" | "loading" | "ready" | "error";

export function SubjectSearch({ onPick }: { onPick: (subject: ActivitySubject) => void }) {
  const listId = useId();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [state, setState] = useState<State>("idle");
  const [result, setResult] = useState<ActivitySubjects | null>(null);
  const [active, setActive] = useState(0);
  const boxRef = useRef<HTMLDivElement>(null);

  const query = text.trim();

  useEffect(() => {
    if (query.length < MIN_LENGTH) {
      // Результаты не стираются: закрывающемуся списку нужно, что показывать
      // во время ухода.
      setState("idle");
      return;
    }
    const controller = new AbortController();
    setState("loading");
    const timer = window.setTimeout(() => {
      fetchActivitySubjects(query, controller.signal)
        .then((data) => {
          setResult(data);
          setActive(0);
          setState("ready");
        })
        .catch(() => {
          if (!controller.signal.aborted) setState("error");
        });
    }, DELAY_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  // Закрыть по нажатию вне поля и по Escape: список лежит поверх ленты.
  const onDismiss = useCallback(() => setOpen(false), []);
  useDismiss(open, boxRef, onDismiss);

  const flat = useMemo(
    () => GROUPS.flatMap((group) => result?.[group.key] ?? []),
    [result],
  );

  const pick = (subject: ActivitySubject | undefined) => {
    // Пока идёт новый запрос, на экране прежняя выдача: Enter по ней увёл бы
    // не туда, куда человек только что допечатал.
    if (!subject || state !== "ready") return;
    onPick(subject);
    setText("");
    setOpen(false);
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActive((i) => (flat.length ? (i + 1) % flat.length : 0));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => (flat.length ? (i - 1 + flat.length) % flat.length : 0));
    } else if (event.key === "Enter") {
      event.preventDefault();
      pick(flat[active]);
    }
  };

  const showList = open && query.length >= MIN_LENGTH;
  const searching = state === "loading";
  const empty = state === "ready" && flat.length === 0;
  let index = -1;

  return (
    // На телефоне — своя строка: рядом с переключателем «Лента / Авторы»
    // подсказке в поле не хватало места даже на первое слово.
    <div ref={boxRef} className="relative w-full min-w-0 md:w-auto md:flex-1">
      <Icon
        name="search"
        className={`pointer-events-none absolute left-3 top-1/2 z-10 -translate-y-1/2 text-[20px] transition-colors duration-fast ${
          showList ? "text-primary" : "text-gray-400"
        }`}
      />
      <input
        type="search"
        role="combobox"
        aria-expanded={showList}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={showList && flat[active] ? `${listId}-${active}` : undefined}
        aria-label="Чью историю смотреть"
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
        placeholder="Компания, специалист или админ: название, почта, логин"
        className="block h-11 w-full rounded-xl border-none bg-[#f0f2f4] pl-10 pr-3 text-sm text-gray-900 transition-[background-color,box-shadow] duration-fast placeholder:text-gray-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-primary"
      />

      <div
        id={listId}
        role="listbox"
        aria-label="Найденные"
        aria-busy={searching}
        aria-hidden={!showList}
        inert={!showList}
        className={`absolute inset-x-0 top-full z-30 mt-2 flex max-h-[min(28rem,70vh)] flex-col overflow-y-auto overscroll-contain p-1.5 ${POPOVER_SURFACE} ${popoverMotion(showList)}`}
      >
        {!result && searching ? <LoadingRows /> : null}

        {state === "error" ? (
          <p className="px-3 py-4 text-sm text-neutral-text-secondary">
            Поиск сейчас не работает. Попробуйте ещё раз.
          </p>
        ) : null}

        {empty ? (
          <div className="flex flex-col items-center gap-1 px-3 py-6 text-center">
            <Icon name="search" className="text-2xl text-gray-300" />
            <p className="text-sm font-bold text-neutral-text">Никого не нашли</p>
            <p className="text-[13px] text-neutral-text-secondary">Проверьте написание.</p>
          </div>
        ) : null}

        {state !== "error" && !empty ? (
          <div
            className={`flex flex-col transition-opacity duration-fast ${
              searching ? "opacity-50" : "opacity-100"
            }`}
          >
            {GROUPS.map((group) => {
              const items = result?.[group.key] ?? [];
              if (!items.length) return null;
              return (
                <div
                  key={group.key}
                  role="group"
                  aria-label={group.title}
                  className="border-t border-[#f0f2f4] pt-1 first:border-t-0 first:pt-0"
                >
                  <p className="px-3 pb-1 pt-2 text-[11px] font-bold uppercase tracking-wide text-neutral-text-secondary">
                    {group.title}
                  </p>
                  {items.map((subject) => {
                    index += 1;
                    const current = index;
                    const isActive = current === active;
                    return (
                      <div
                        key={`${subject.kind}-${subject.id}`}
                        id={`${listId}-${current}`}
                        role="option"
                        aria-selected={isActive}
                        onPointerEnter={() => setActive(current)}
                        onClick={() => pick(subject)}
                        className={`flex cursor-pointer items-center gap-3 rounded-xl px-2.5 py-2 transition-colors duration-fast ${
                          isActive ? "bg-[#f0f2f4]" : "bg-transparent"
                        }`}
                      >
                        <span
                          className={`flex size-9 shrink-0 items-center justify-center rounded-full transition-colors duration-fast ${
                            isActive
                              ? "bg-white text-primary shadow-sm"
                              : "bg-[#f0f2f4] text-neutral-text-secondary"
                          }`}
                        >
                          <Icon name={group.icon} className="text-xl" />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="flex min-w-0 items-baseline gap-2">
                            <span className="truncate text-sm font-bold text-neutral-text">
                              <Highlight text={subject.name} query={query} />
                            </span>
                            {subject.deleted ? (
                              <span className="shrink-0 rounded-md bg-[#f0f2f4] px-1.5 text-[11px] text-neutral-text-secondary">
                                удалён
                              </span>
                            ) : null}
                          </span>
                          <span className="block truncate text-[13px] text-neutral-text-secondary">
                            {subjectLine(subject)}
                          </span>
                        </span>
                        {/* Подпись только у выбранной строки: на каждой строке
                            она повторяла бы одно и то же и шумела. Место держится,
                            чтобы строка не прыгала при наведении. */}
                        <span
                          aria-hidden={!isActive}
                          className={`hidden shrink-0 items-center gap-1 text-[13px] font-bold text-primary transition-opacity duration-fast sm:inline-flex ${
                            isActive ? "opacity-100" : "opacity-0"
                          }`}
                        >
                          {group.action}
                          <Icon name="arrow_forward" className="text-base" />
                        </span>
                      </div>
                    );
                  })}
                </div>
              );
            })}
          </div>
        ) : null}

        {flat.length > 0 && !empty && state !== "error" ? (
          <div className="mx-1 mt-1.5 flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 border-t border-[#f0f2f4] px-2 pb-1 pt-2.5 text-[12px] text-neutral-text-secondary">
            <span className="min-w-0 flex-1 basis-60">
              Компания и специалист: что происходило с их объектами. Администратор: что он делал
              сам.
            </span>
            <span className="hidden shrink-0 items-center gap-1.5 sm:inline-flex">
              <Kbd>↑</Kbd>
              <Kbd>↓</Kbd>
              выбрать
              <Kbd>Enter</Kbd>
              открыть
            </span>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function subjectLine(subject: ActivitySubject): string {
  const id = `id ${subject.id}`;
  if (!subject.last_event_at) return `${id}. Действий пока нет.`;
  return `${id}. ${plural(subject.events_30d, "действие", "действия", "действий")} за 30 дней. Последнее ${formatMoscow(subject.last_event_at)}.`;
}

function Kbd({ children }: { children: React.ReactNode }) {
  return (
    <kbd className="inline-flex h-5 min-w-5 items-center justify-center rounded-md border border-neutral-border bg-white px-1 font-sans text-[11px] font-bold text-neutral-text shadow-[0_1px_0_rgba(17,20,24,0.08)]">
      {children}
    </kbd>
  );
}

/** Пока первый ответ не пришёл: скелет строк, а не надпись, чтобы список не прыгал. */
function LoadingRows() {
  return (
    <div className="flex flex-col gap-1 p-1" aria-hidden>
      {[0, 1].map((row) => (
        <div key={row} className="flex items-center gap-3 px-1.5 py-1.5">
          <span className="size-9 shrink-0 animate-pulse rounded-full bg-[#f0f2f4]" />
          <span className="flex flex-1 flex-col gap-1.5">
            <span className="h-3 w-2/5 animate-pulse rounded bg-[#f0f2f4]" />
            <span className="h-2.5 w-3/5 animate-pulse rounded bg-[#f0f2f4]" />
          </span>
        </div>
      ))}
    </div>
  );
}

/** Совпадение выделено цветом: видно, почему строка попала в выдачу. */
function Highlight({ text, query }: { text: string; query: string }) {
  const at = text.toLowerCase().indexOf(query.toLowerCase());
  if (!query || at < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, at)}
      <mark className="rounded-sm bg-primary/10 text-primary">
        {text.slice(at, at + query.length)}
      </mark>
      {text.slice(at + query.length)}
    </>
  );
}
