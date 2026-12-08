"use client";

import { useEffect, useRef, useState } from "react";

import { BottomSheet } from "@/components/cabinet/BottomSheet";
import { SEARCH_DEBOUNCE_MS } from "@/lib/search-debounce";
import { typesenseSearch } from "@/lib/typesense";

export type PickedSpecialist = {
  id: number;
  name: string;
  avatar: string | null;
};

type SpecialistDoc = {
  id: string | number;
  full_name?: string | null;
  specializations?: string[] | null;
  avatar_thumbnail?: string | null;
  is_public?: boolean;
};

const PER_PAGE = 15;

export function SpecialistSelectSheet({
  open,
  onClose,
  selectedId,
  onSelect,
}: {
  open: boolean;
  onClose: () => void;
  selectedId: number | null;
  onSelect: (specialist: PickedSpecialist) => void;
}) {
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [items, setItems] = useState<SpecialistDoc[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);

  const inputRef = useRef<HTMLInputElement>(null);
  const requestId = useRef(0);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setDebouncedQuery("");
    setActiveIndex(0);
    const timer = setTimeout(() => inputRef.current?.focus(), 60);
    return () => clearTimeout(timer);
  }, [open]);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(query.trim()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    const id = ++requestId.current;
    setLoading(true);
    setError(false);

    void (async () => {
      try {
        const result = await typesenseSearch<SpecialistDoc>(
          {
            collection: "specialists",
            q: debouncedQuery || "*",
            query_by: "full_name,about",
            query_by_weights: "4,1",
            per_page: PER_PAGE,
            page: 1,
          },
          "admin",
        );
        if (id !== requestId.current) return;
        if (result.error) {
          setError(true);
          return;
        }
        const docs = (result.hits ?? []).map((hit) => hit.document);
        setItems(docs);
        setActiveIndex(0);
      } catch {
        if (id === requestId.current) setError(true);
      } finally {
        if (id === requestId.current) setLoading(false);
      }
    })();
  }, [open, debouncedQuery]);

  function choose(doc: SpecialistDoc) {
    onSelect({
      id: Number(doc.id),
      name: doc.full_name || `Специалист #${doc.id}`,
      avatar: doc.avatar_thumbnail || null,
    });
    onClose();
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (!items.length) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((prev) => (prev + 1) % items.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((prev) => (prev - 1 + items.length) % items.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      const target = items[activeIndex];
      if (target) choose(target);
    }
  }

  return (
    <BottomSheet open={open} onClose={onClose} title="Выбор специалиста">
      <div className="flex flex-col gap-3">
        <div className="relative">
          <span className="material-symbols-outlined pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-xl text-gray-400">
            search
          </span>
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Поиск по имени..."
            aria-label="Поиск специалиста по имени"
            className="block w-full rounded-lg border-none bg-[#f0f2f4] py-2.5 pl-10 pr-3 text-base text-gray-900 placeholder:text-gray-500 focus:bg-white focus:ring-2 focus:ring-primary md:text-sm"
          />
        </div>

        {/* Фиксированная высота: окно не сжимается и не прыгает при вводе. */}
        <div className="h-[340px] overflow-y-auto rounded-lg border border-gray-100 bg-white">
          {loading && items.length === 0 ? (
            <div className="space-y-2 p-3">
              {Array.from({ length: 5 }).map((_, index) => (
                <div key={index} className="flex items-center gap-3 p-2">
                  <div className="size-10 shrink-0 animate-pulse rounded-full bg-gray-200" />
                  <div className="flex-1 space-y-1.5">
                    <div className="h-4 w-2/3 animate-pulse rounded bg-gray-200" />
                    <div className="h-3 w-1/2 animate-pulse rounded bg-gray-100" />
                  </div>
                </div>
              ))}
            </div>
          ) : error ? (
            <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center">
              <span className="material-symbols-outlined text-4xl text-red-400">
                error_outline
              </span>
              <p className="text-sm font-medium text-neutral-text">
                Не удалось загрузить специалистов
              </p>
            </div>
          ) : items.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center">
              <span className="material-symbols-outlined text-4xl text-gray-300">
                person_search
              </span>
              <p className="text-sm text-neutral-text-secondary">Специалисты не найдены</p>
            </div>
          ) : (
            <ul role="listbox" className="divide-y divide-gray-100">
              {items.map((doc, index) => {
                const docId = Number(doc.id);
                const isSelected = selectedId === docId;
                const isActive = index === activeIndex;
                const specs = (doc.specializations ?? []).join(", ");
                return (
                  <li key={doc.id} role="option" aria-selected={isSelected}>
                    <button
                      type="button"
                      onClick={() => choose(doc)}
                      onMouseEnter={() => setActiveIndex(index)}
                      className={`flex min-h-12 w-full items-center gap-3 px-3 py-2.5 text-left transition-colors ${
                        isActive ? "bg-primary/5" : "hover:bg-gray-50"
                      }`}
                    >
                      {doc.avatar_thumbnail ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={doc.avatar_thumbnail}
                          alt=""
                          className="size-10 shrink-0 rounded-full object-cover"
                        />
                      ) : (
                        <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-[#f0f2f4] text-gray-400">
                          <span className="material-symbols-outlined text-xl">person</span>
                        </span>
                      )}

                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="truncate text-sm font-semibold text-neutral-text">
                            {doc.full_name || `Специалист #${doc.id}`}
                          </span>
                          {doc.is_public === false ? (
                            <span className="shrink-0 rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-700">
                              Скрыт
                            </span>
                          ) : null}
                        </div>
                        {specs ? (
                          <p className="truncate text-xs text-neutral-text-secondary">{specs}</p>
                        ) : null}
                      </div>

                      {isSelected ? (
                        <span className="material-symbols-outlined shrink-0 text-xl text-primary">
                          check
                        </span>
                      ) : null}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </BottomSheet>
  );
}
