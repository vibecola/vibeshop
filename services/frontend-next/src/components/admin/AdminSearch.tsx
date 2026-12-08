"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { NavLink } from "@/components/cabinet/NavLink";
import { Icon, type IconName } from "@/components/icons";
import {
  KIND_META,
  PER_BRANCH,
  SEARCH_KINDS,
  searchEntities,
  searchScreens,
  type EntityResults,
  type KindResult,
  type SearchKind,
  type SearchRow,
  type SearchScreen,
} from "@/lib/admin-search";
import { tablistKeyDown } from "@/components/cabinet/tablist";

/**
 * Поиск по админке: поле над меню и шторка с выдачей, Ctrl+K с любого экрана.
 *
 * Поле в сайдбаре, а не одно сочетание клавиш: о сочетании без видимого поля
 * никто не узнает, а на телефоне клавиатуры с Ctrl нет вовсе. Нажатие по полю
 * и Ctrl+K открывают одну и ту же шторку.
 *
 * Шторка уходит порталом в `<body>`. Поле стоит в сайдбаре, а на телефоне
 * сайдбар выезжает сдвигом (`translate`), и сдвинутый предок становится точкой
 * отсчёта для `fixed`: шторка встала бы внутри меню, а не поверх экрана.
 *
 * Логика выдачи (что ищем, куда ведём) — в `lib/admin-search.ts`, здесь только
 * экран: вкладки, стрелки, Enter.
 */

type Tab = "all" | SearchKind;

/** С какой длины запроса спрашивать сервер. Разделы ищутся с первой буквы. */
const MIN_QUERY = 2;
/** Пауза после последней буквы: запрос на каждую букву — это лимит ручки. */
const DEBOUNCE_MS = 250;
/** Сколько строк каждой вкладки видно на «Все». */
const PREVIEW = { screens: 5, entity: 3 } as const;

/**
 * Событие «открой поиск» для кнопки из ящика нижней панели. Шторка у поиска
 * одна и живёт в сайдбаре (на телефоне он спрятан, но смонтирован): второй
 * `AdminSearch` в ящике повесил бы второй обработчик Ctrl+K, и два
 * переключения подряд не открывали бы ничего.
 */
const OPEN_EVENT = "admin-search:open";

/** Кнопка поиска для ящика «Ещё» на телефоне: открывает ту же шторку. */
export function AdminSearchButton() {
  return (
    <button
      type="button"
      onClick={() => window.dispatchEvent(new Event(OPEN_EVENT))}
      aria-haspopup="dialog"
      className="flex h-11 w-full items-center gap-3 rounded-xl border border-gray-200 bg-gray-50 px-3 text-left text-[15px] text-neutral-text-secondary transition-[background-color,scale] duration-fast ease-settle active:scale-[0.98]"
    >
      <Icon name="search" className="shrink-0 text-xl text-gray-400" />
      <span className="min-w-0 flex-1 truncate">Раздел, компания, товар</span>
    </button>
  );
}

export function AdminSearch({ screens: allScreens }: { screens: SearchScreen[] }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [tab, setTab] = useState<Tab>("all");
  const [entities, setEntities] = useState<EntityResults | null>(null);
  const [loading, setLoading] = useState(false);
  const [retry, setRetry] = useState(0);
  const [active, setActive] = useState(0);
  const [portalReady, setPortalReady] = useState(false);
  const [mac, setMac] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const idBase = useId();

  // Портал и подпись клавиши — после гидрации: на сервере нет ни `document`,
  // ни платформы, и разметка первого кадра обязана совпасть с серверной.
  useEffect(() => {
    setPortalReady(true);
    setMac(/Mac|iPhone|iPad/.test(navigator.platform));
  }, []);

  // Ctrl+K и ⌘K. По `code`, а не по `key`: в русской раскладке `key` — «л».
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.code === "KeyK") {
        event.preventDefault();
        setOpen((value) => !value);
      }
    }
    const onOpen = () => setOpen(true);
    document.addEventListener("keydown", onKeyDown);
    window.addEventListener(OPEN_EVENT, onOpen);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      window.removeEventListener(OPEN_EVENT, onOpen);
    };
  }, []);

  // Фокус в поле на открытии, а прежний запрос выделен: следующая буква
  // начинает новый поиск, а стрелка вправо продолжает старый.
  useEffect(() => {
    if (!open) return;
    const frame = requestAnimationFrame(() => {
      inputRef.current?.focus({ preventScroll: true });
      inputRef.current?.select();
    });
    return () => cancelAnimationFrame(frame);
  }, [open]);

  const trimmed = query.trim();
  const asksServer = trimmed.length >= MIN_QUERY;

  useEffect(() => {
    if (!open || !asksServer) {
      setEntities(null);
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    const timer = window.setTimeout(async () => {
      let result;
      try {
        result = await searchEntities(trimmed, controller.signal);
      } catch {
        // Отменили сами: следующая буква или закрытие поиска. `apiFetch`
        // отмену бросает, а не отдаёт `null`, и без этого она уходила в
        // GlitchTip необработанным AbortError.
        return;
      }
      if (controller.signal.aborted) return;
      setEntities(result);
      setLoading(false);
    }, DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [open, asksServer, trimmed, retry]);

  const screens = useMemo(
    () => (trimmed ? searchScreens(allScreens, trimmed) : []),
    [allScreens, trimmed],
  );

  const kindResult = (kind: SearchKind): KindResult | null => {
    if (kind === "screens") return trimmed ? { ok: true, found: screens.length, rows: screens } : null;
    if (!entities?.ok) return null;
    return entities.byKind[kind];
  };

  // Что сейчас на экране, одним списком: по нему ходят стрелки.
  const sections = (tab === "all" ? SEARCH_KINDS : [tab]).map((kind) => {
    const result = kindResult(kind);
    const limit = tab === "all" ? (kind === "screens" ? PREVIEW.screens : PREVIEW.entity) : Infinity;
    const rows = result?.ok ? result.rows.slice(0, limit) : [];
    return { kind, result, rows };
  });
  const visible = sections.flatMap((section) => section.rows);

  useEffect(() => setActive(0), [trimmed, tab, entities]);

  const rowId = (row: SearchRow) => `${idBase}-${row.key}`;

  useEffect(() => {
    const row = visible[active];
    if (row) document.getElementById(rowId(row))?.scrollIntoView({ block: "nearest" });
    // `visible` пересобирается на каждом рендере; прокручивать надо по смене
    // выбранной строки, а не по каждому рендеру.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  function onInputKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!visible.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((index) => (index + step + visible.length) % visible.length);
    } else if (event.key === "Enter") {
      const row = visible[active];
      if (!row) return;
      event.preventDefault();
      // Нажатие по строке, а не `router.push`: строка — `NavLink`, и правило
      // «без связи в раздел не ходим» живёт в нём.
      document.getElementById(rowId(row))?.click();
    }
  }

  const close = () => setOpen(false);
  const nothingYet = !trimmed;
  const waitingFirst = asksServer && loading && !entities;
  const empty =
    !!trimmed &&
    !loading &&
    visible.length === 0 &&
    (!asksServer || (entities?.ok ?? false));

  const toolbar = (
    <div className="flex flex-col gap-3">
      <label className="relative block">
        <span className="sr-only">Что найти</span>
        <Icon
          name="search"
          className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xl text-gray-400"
        />
        <input
          ref={inputRef}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={onInputKeyDown}
          placeholder="Раздел, компания, товар, специалист"
          enterKeyHint="go"
          autoComplete="off"
          spellCheck={false}
          aria-activedescendant={visible[active] ? rowId(visible[active]) : undefined}
          className="h-11 w-full rounded-xl border border-gray-200 bg-gray-50 pl-10 pr-10 text-[15px] text-neutral-text outline-none transition-colors duration-fast placeholder:text-gray-400 focus:border-primary focus:bg-white"
        />
        {loading ? (
          <span className="absolute right-3 top-1/2 size-4 -translate-y-1/2 animate-spin rounded-full border-2 border-gray-200 border-t-primary" />
        ) : null}
      </label>

      <div role="tablist"
      onKeyDown={tablistKeyDown} aria-label="Что искать" className="flex flex-wrap gap-1.5">
        <TabButton
          selected={tab === "all"}
          onClick={() => setTab("all")}
          icon="manage_search"
          label="Все"
        />
        {SEARCH_KINDS.map((kind) => {
          const result = kindResult(kind);
          return (
            <TabButton
              key={kind}
              selected={tab === kind}
              onClick={() => setTab(kind)}
              icon={KIND_META[kind].icon}
              label={KIND_META[kind].label}
              count={result?.ok ? result.found : null}
            />
          );
        })}
      </div>
    </div>
  );

  const sheet = (
    <BottomSheet open={open} onClose={close} title="Поиск по админке" wide toolbar={toolbar}>
      {/* Высота не прыгает с каждой буквой: диалог стоит посреди экрана, и
          короткая выдача тянула бы его верх вниз, а длинная вверх. */}
      <div className="flex min-h-[50svh] flex-col gap-5">
        {nothingYet ? (
          <Hint>
            Ищет разделы админки, компании, специалистов, товары и проекты. Компании находятся
            и по тому, что они продают.
          </Hint>
        ) : null}

        {entities && !entities.ok ? (
          <div className="flex items-center justify-between gap-3 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700">
            <span>{entities.error}</span>
            <button
              type="button"
              onClick={() => setRetry((value) => value + 1)}
              className="shrink-0 font-semibold hover:underline"
            >
              Повторить
            </button>
          </div>
        ) : null}

        {sections.map(({ kind, result, rows }) =>
          result && !result.ok ? (
            <Section key={kind} kind={kind}>
              <p className="px-3 text-sm text-red-600">{result.error}</p>
            </Section>
          ) : rows.length ? (
            <Section
              key={kind}
              kind={kind}
              found={result?.ok ? result.found : undefined}
              more={
                tab === "all" && result?.ok && result.found > rows.length
                  ? () => setTab(kind)
                  : undefined
              }
            >
              {rows.map((row) => {
                const index = visible.indexOf(row);
                return (
                  <ResultRow
                    key={row.key}
                    id={rowId(row)}
                    row={row}
                    active={index === active}
                    onHover={() => setActive(index)}
                    onGo={close}
                  />
                );
              })}
              {tab !== "all" && kind !== "screens" && result?.ok && result.found > rows.length ? (
                <p className="px-3 pt-1 text-xs text-neutral-text-secondary">
                  Показаны первые {PER_BRANCH} из {result.found}. Уточните запрос.
                </p>
              ) : null}
            </Section>
          ) : null,
        )}

        {waitingFirst ? <Hint>Ищу…</Hint> : null}
        {empty ? <Hint>Ничего не нашлось.</Hint> : null}

        {asksServer && tab !== "screens" ? (
          <p className="mt-auto text-xs leading-5 text-neutral-text-secondary">
            Поиск видит то же, что покупатели в приложении. Скрытые компании и снятые с публикации
            товары и проекты сюда не попадают.
          </p>
        ) : null}
      </div>
    </BottomSheet>
  );

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
        className="flex w-full items-center gap-3 rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-left text-sm text-neutral-text-secondary transition-colors duration-fast hover:border-gray-300 hover:bg-gray-100"
      >
        <Icon name="search" className="shrink-0 text-xl text-gray-400" />
        <span className="min-w-0 flex-1 truncate">Поиск</span>
        <kbd className="hidden shrink-0 rounded-md border border-gray-200 bg-white px-1.5 py-0.5 font-sans text-[11px] font-semibold text-gray-500 md:inline">
          {mac ? "⌘K" : "Ctrl K"}
        </kbd>
      </button>
      {portalReady ? createPortal(sheet, document.body) : null}
    </>
  );
}

function TabButton({
  selected,
  onClick,
  icon,
  label,
  count,
}: {
  selected: boolean;
  onClick: () => void;
  icon: IconName;
  label: string;
  count?: number | null;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={selected}
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[13px] font-semibold transition-colors duration-fast ${
        selected
          ? "border-primary bg-primary/10 text-primary"
          : "border-gray-200 bg-white text-neutral-text-secondary hover:border-gray-300 hover:text-neutral-text"
      }`}
    >
      <Icon name={icon} className="text-lg" />
      {label}
      {count != null ? (
        <span
          className={`min-w-[1.25rem] rounded-full px-1.5 text-center text-[11px] font-bold ${
            selected ? "bg-primary text-white" : count ? "bg-gray-100 text-neutral-text-secondary" : "bg-gray-50 text-gray-400"
          }`}
        >
          {count > 999 ? "999+" : count}
        </span>
      ) : null}
    </button>
  );
}

function Section({
  kind,
  found,
  more,
  children,
}: {
  kind: SearchKind;
  found?: number;
  more?: () => void;
  children: React.ReactNode;
}) {
  return (
    <section className="flex flex-col gap-0.5">
      <header className="flex items-center gap-2 px-3 pb-1 text-sm font-bold text-gray-500">
        <Icon name={KIND_META[kind].icon} className="text-lg" />
        <span className="flex-1">{KIND_META[kind].label}</span>
        {more ? (
          <button
            type="button"
            onClick={more}
            className="text-[13px] font-semibold text-primary hover:underline"
          >
            Все {found}
          </button>
        ) : null}
      </header>
      {children}
    </section>
  );
}

function ResultRow({
  id,
  row,
  active,
  onHover,
  onGo,
}: {
  id: string;
  row: SearchRow;
  active: boolean;
  onHover: () => void;
  onGo: () => void;
}) {
  return (
    <NavLink
      id={id}
      href={row.href}
      onClick={onGo}
      onMouseMove={onHover}
      className={`flex items-center gap-3 rounded-xl px-3 py-2 transition-colors duration-fast ${
        active ? "bg-primary/10" : "hover:bg-gray-50"
      }`}
    >
      <span
        className={`flex size-10 shrink-0 items-center justify-center overflow-hidden border border-gray-100 bg-gray-50 ${
          row.round ? "rounded-full" : "rounded-lg"
        }`}
      >
        {row.image ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={row.image} alt="" loading="lazy" className="size-full object-cover" />
        ) : (
          <Icon name={row.icon} className="text-[22px] text-gray-500" />
        )}
      </span>
      <span className="min-w-0 flex-1">
        <span
          className={`block truncate text-sm font-semibold ${active ? "text-primary" : "text-neutral-text"}`}
        >
          {row.title}
        </span>
        {row.subtitle ? (
          <span className="block truncate text-xs text-neutral-text-secondary">{row.subtitle}</span>
        ) : null}
      </span>
      {active ? (
        <Icon name="keyboard_return" className="hidden shrink-0 text-lg text-gray-400 md:block" />
      ) : null}
    </NavLink>
  );
}

function Hint({ children }: { children: React.ReactNode }) {
  return <p className="px-3 py-6 text-center text-sm leading-6 text-neutral-text-secondary">{children}</p>;
}
