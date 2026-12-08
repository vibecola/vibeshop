"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { apiFetch } from "@/lib/auth-client";
import type { SearchParams, SearchResult } from "@/lib/typesense";

/**
 * Выбор получателя при передаче материала — порт static/js/transfer-picker.js.
 *
 * Одна шторка на две передачи: статьи редакции (/admin/articles) и админские
 * видео (/admin/videos). Обе — это выбор получателя и один POST, различается
 * ручка и набор допустимых типов, поэтому список, поиск и предупреждение живут
 * здесь, а не в двух копиях.
 *
 * Типы задаёт вызывающий: у статьи владельцем может быть только специалист (в
 * mydb.articles есть specialist_id и ничего про компании), у видео — специалист
 * или компания. Когда тип один, переключатель не рисуется.
 *
 * Список берётся прямо из Typesense: списочных ручек в API нет. Ключ админский,
 * а не публичный, — передать материал можно и тому, чей профиль ещё не прошёл
 * модерацию, а публичный ключ таких не показывает.
 *
 * Против оригинала изменился только способ вызова: там была императивная
 * `window.openTransferPicker(options)`, здесь — обычный управляемый компонент.
 *
 * Поверхность — общая шторка кабинета (`components/cabinet/BottomSheet`): на
 * телефоне снизу, выше 768px диалог посреди экрана. Своя рамка тут не только
 * повторяла чужую разметку, но и снимала замок прокрутки в одиночку: вопрос
 * `useConfirm`, закрывшись поверх неё, отпускал страницу под всё ещё открытым
 * окном. Замок в шторке считается, а не ставится флагом.
 *
 * На время передачи шторка запирается (`dismissible={!busy}`): гаснут разом
 * крестик, Escape, нажатие по фону и жест. Одна дверь, оставленная открытой,
 * свела бы остальные три на нет.
 */

const KEY_ENDPOINT = "/api/search/key/admin";
const PER_PAGE = 10;
const DEBOUNCE = 300;

/**
 * Свой, админский ключ поиска — не общий кеш `getSearchKey` из lib/typesense:
 * тот навсегда привязан к ключу компании (`/api/search/key/company`), и
 * делить один module-level кеш между company- и admin-скоупом означало бы
 * получать то одну выборку, то другую в зависимости от того, кто спросил
 * первым.
 */
let cachedAdminKey: { key: string; nodeUrl: string } | null = null;
let cachedAdminExpiresAt = 0;

async function getAdminSearchKey(): Promise<{ key: string; nodeUrl: string }> {
  if (cachedAdminKey && Date.now() / 1000 < cachedAdminExpiresAt - 60) return cachedAdminKey;
  const res = await apiFetch(KEY_ENDPOINT);
  if (!res || !res.ok) throw new Error("Не удалось получить ключ поиска");
  const data = (await res.json()) as { key: string; node_url: string; expires_at: number };
  cachedAdminKey = { key: data.key, nodeUrl: data.node_url };
  cachedAdminExpiresAt = data.expires_at;
  return cachedAdminKey;
}

async function adminSearch<T>(params: SearchParams): Promise<SearchResult<T>> {
  const { key, nodeUrl } = await getAdminSearchKey();
  const res = await fetch(`${nodeUrl}/multi_search`, {
    method: "POST",
    headers: { "X-TYPESENSE-API-KEY": key, "Content-Type": "application/json" },
    body: JSON.stringify({ searches: [params] }),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = (await res.json()) as { results: SearchResult<T>[] };
  return data.results[0];
}

export type TargetType = "specialist" | "company";

type TargetDoc = {
  id: string | number;
  full_name?: string | null;
  name?: string | null;
  about?: string | null;
  description?: string | null;
  specializations?: string[] | null;
  avatar_thumbnail?: string | null;
  logo_thumbnail?: string | null;
  is_public?: boolean;
};

type TargetConfig = {
  label: string;
  collection: string;
  queryBy: string;
  queryByWeights: string;
  searchPlaceholder: string;
  emptyText: string;
  errorText: string;
  fallbackName: string;
  icon: string;
  name: (doc: TargetDoc) => string;
  note: (doc: TargetDoc) => string;
  photo: (doc: TargetDoc) => string;
  hiddenHint: string;
};

/** Всё, чем типы получателей отличаются друг от друга, — в одной таблице. */
const TARGETS: Record<TargetType, TargetConfig> = {
  specialist: {
    label: "Эксперт",
    collection: "specialists",
    queryBy: "full_name,about",
    queryByWeights: "4,1",
    searchPlaceholder: "Имя эксперта",
    emptyText: "Эксперты не найдены",
    errorText: "Не удалось загрузить список экспертов",
    fallbackName: "эксперт",
    icon: "person",
    name: (doc) => doc.full_name || "Без имени",
    note: (doc) => (doc.specializations ?? []).join(", "),
    photo: (doc) => doc.avatar_thumbnail || "",
    hiddenHint:
      "Профиль эксперта не опубликован: материал уйдёт к нему, но из публичного " +
      "поиска пропадёт, пока профиль не пройдёт модерацию.",
  },
  company: {
    label: "Компания",
    collection: "companies",
    queryBy: "name,description",
    queryByWeights: "4,1",
    searchPlaceholder: "Название компании",
    emptyText: "Компании не найдены",
    errorText: "Не удалось загрузить список компаний",
    fallbackName: "компания",
    icon: "storefront",
    name: (doc) => doc.name || "Без названия",
    note: (doc) => doc.description || "",
    photo: (doc) => doc.logo_thumbnail || "",
    hiddenHint:
      "Профиль компании не опубликован: материал уйдёт к ней, но из публичного " +
      "поиска пропадёт, пока профиль не пройдёт модерацию.",
  },
};

export type TransferTarget = {
  type: TargetType;
  id: number;
  name: string;
  doc: TargetDoc;
};

type Props = {
  open: boolean;
  onClose: () => void;
  title?: string;
  /** Что именно передаётся — подзаголовок модалки. */
  subtitle?: string;
  /** Допустимые типы получателя. По умолчанию только специалист. */
  types?: TargetType[];
  /** Брошенная ошибка показывается в модалке, модалка остаётся открытой. */
  onTransfer: (target: TransferTarget) => Promise<void>;
};

export function TransferPicker({
  open,
  onClose,
  title = "Передать материал",
  subtitle = "",
  types = ["specialist"],
  onTransfer,
}: Props) {
  const allowed = types.filter((t) => TARGETS[t]);
  const typeList: TargetType[] = allowed.length ? allowed : ["specialist"];

  const [activeType, setActiveType] = useState<TargetType>(typeList[0]);
  const [query, setQuery] = useState("");
  const [docs, setDocs] = useState<TargetDoc[] | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [selected, setSelected] = useState<TargetDoc | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  const target = TARGETS[activeType];

  // Открытие — всегда с чистого листа: прошлый выбор относился к прошлой
  // передаче, и «оставшийся» получатель — это отправка не тому.
  useEffect(() => {
    if (!open) return;
    setActiveType(typeList[0]);
    setQuery("");
    setSelected(null);
    setError(null);
    setBusy(false);
    // Фокус ставится на открытии, а не атрибутом `autoFocus`: шторка не
    // размонтируется в закрытом виде, и атрибут сработал бы один раз на
    // загрузке страницы, уведя каретку в закрытую поверхность.
    searchRef.current?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setDocs(null);
    setLoadError(false);

    const timer = setTimeout(async () => {
      try {
        const result = await adminSearch<TargetDoc>({
          collection: target.collection,
          q: query || "*",
          query_by: target.queryBy,
          query_by_weights: target.queryByWeights,
          per_page: PER_PAGE,
        });
        if (result.error) throw new Error(result.error);
        // Пока шёл запрос, могли переключить тип — чужую выдачу не рисуем.
        if (cancelled) return;
        setDocs((result.hits ?? []).map((h) => h.document));
      } catch (err) {
        console.error("Не удалось загрузить получателей:", err);
        if (!cancelled) setLoadError(true);
      }
    }, query ? DEBOUNCE : 0);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [open, activeType, query, target]);

  const switchType = (type: TargetType) => {
    if (busy || type === activeType) return;
    setActiveType(type);
    // id специалистов и компаний идут из разных последовательностей: выбор,
    // переживший смену типа, адресовал бы не того.
    setSelected(null);
    setQuery("");
  };

  const submit = async () => {
    if (!selected || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onTransfer({
        type: activeType,
        id: Number(selected.id),
        name: target.name(selected) || target.fallbackName,
        doc: selected,
      });
      onClose();
    } catch (err) {
      setError((err as Error).message || "Не удалось передать материал");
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
      subtitle={subtitle || undefined}
      toolbar={
        <>
          {typeList.length >= 2 && (
            <div className="mb-3 flex gap-1 rounded-lg bg-[#f0f2f4] p-1">
              {typeList.map((type) => (
                <button
                  key={type}
                  type="button"
                  onClick={() => switchType(type)}
                  className={`flex-1 rounded-md px-3 py-1.5 text-sm transition ${
                    type === activeType
                      ? "text-primary bg-white font-semibold shadow-sm"
                      : "font-medium text-[#617589] hover:text-[#111418]"
                  }`}
                >
                  {TARGETS[type].label}
                </button>
              ))}
            </div>
          )}
          <div className="flex h-10 items-center gap-2 rounded-lg border border-gray-200 px-3">
            <span className="material-symbols-outlined text-[#a0acb8]" style={{ fontSize: 18 }}>
              search
            </span>
            <input
              ref={searchRef}
              type="text"
              value={query}
              placeholder={target.searchPlaceholder}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key !== "Escape") return;
                // Первым Escape очищаем поиск, вторым закрываем: иначе
                // опечатка в запросе стоит закрытой шторки.
                e.stopPropagation();
                if (query) setQuery("");
                else if (!busy) onClose();
              }}
              className="h-full w-full border-0 bg-transparent text-sm text-[#111418] outline-none placeholder:text-[#a0acb8]"
            />
          </div>
        </>
      }
      footer={
        <>
          {/* Предупреждение — на выбранном, а не в списке: там оно объясняет
              последствие именно этой передачи. */}
          {selected?.is_public === false && (
            <p className="mb-2 rounded-lg bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800">
              {target.hiddenHint}
            </p>
          )}
          {error && <p className="mb-2 text-xs font-semibold text-red-600">{error}</p>}
          <div className="flex gap-2.5">
            <button
              type="button"
              onClick={onClose}
              disabled={busy}
              className="h-12 flex-1 rounded-lg border border-gray-200 bg-white text-[15px] font-bold text-[#617589] transition hover:bg-gray-50 disabled:opacity-60"
            >
              Отмена
            </button>
            <button
              type="button"
              onClick={submit}
              disabled={!selected || busy}
              className="bg-primary h-12 flex-1 rounded-lg text-[15px] font-bold text-white transition hover:bg-blue-600 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy ? "Передаём…" : "Передать"}
            </button>
          </div>
        </>
      }
    >
      <div className="flex flex-col">
        {loadError ? (
          <p className="px-3 py-6 text-center text-sm text-red-600">{target.errorText}</p>
        ) : docs === null ? (
          <p className="px-3 py-6 text-center text-sm text-[#617589]">Загрузка…</p>
        ) : docs.length === 0 ? (
          <p className="px-3 py-6 text-center text-sm text-[#617589]">{target.emptyText}</p>
        ) : (
          docs.map((doc) => {
            const active = selected != null && String(selected.id) === String(doc.id);
            const photo = target.photo(doc);
            const note = target.note(doc);
            return (
              <button
                key={String(doc.id)}
                type="button"
                onClick={() => setSelected(doc)}
                className={`flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left transition hover:bg-gray-50 ${
                  active ? "bg-blue-50" : ""
                }`}
              >
                {photo ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={photo}
                    alt=""
                    loading="lazy"
                    className="size-9 shrink-0 rounded-full object-cover"
                  />
                ) : (
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-[#f0f2f4] text-[#a0acb8]">
                    <span className="material-symbols-outlined" style={{ fontSize: 18 }}>
                      {target.icon}
                    </span>
                  </span>
                )}
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-bold text-[#111418]">
                    {target.name(doc)}
                  </span>
                  {note && (
                    <span className="block truncate text-xs text-[#617589]">{note}</span>
                  )}
                </span>
                {/* Профиль вне публичного поиска отмечаем сразу: материал
                    уедет и к такому получателю, но публично пропадёт. */}
                {doc.is_public === false && (
                  <span className="shrink-0 rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-700">
                    Профиль скрыт
                  </span>
                )}
                <span
                  className={`material-symbols-outlined shrink-0 ${
                    active ? "text-primary" : "text-transparent"
                  }`}
                  style={{ fontSize: 20 }}
                >
                  check_circle
                </span>
              </button>
            );
          })
        )}
      </div>
    </BottomSheet>
  );
}
