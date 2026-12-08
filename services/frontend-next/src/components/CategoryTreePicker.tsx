"use client";

import { useState, type ReactNode } from "react";

type TreeOption = { id: number; name: string; path: string };

export function CategoryTreePicker<T extends TreeOption>({
  options,
  searching,
  selectedId,
  disabled,
  onPick,
  renderMeta,
}: {
  options: readonly T[];
  searching: boolean;
  selectedId: number | null;
  disabled?: boolean;
  onPick: (option: T) => void;
  renderMeta?: (option: T) => ReactNode;
}) {
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const row = "flex min-h-11 w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-left text-sm hover:bg-gray-50 focus-visible:outline-primary disabled:opacity-50";

  function renderOption(option: T) {
    return (
        <button key={option.id} type="button" className={row} disabled={disabled}
          aria-pressed={option.id === selectedId} onClick={() => onPick(option)}>
          <span className="min-w-0 break-words">
            <span className={option.id === selectedId ? "font-semibold text-primary" : "font-medium"}>
              {option.name}
            </span>
            {searching && option.path !== option.name ? (
              <span className="block text-xs text-neutral-text-secondary">
                {option.path.split(" / ").slice(0, -1).join(" / ")}
              </span>
            ) : null}
          </span>
          <span className="shrink-0 text-xs text-neutral-text-secondary">{renderMeta?.(option)}</span>
        </button>
    );
  }

  function renderLevel(branch: string[]) {
    const folders = new Set<string>();
    const leaves: T[] = [];

    for (const option of options) {
      const parts = option.path.split(" / ");
      if (!branch.every((name, index) => parts[index] === name)) continue;
      if (parts.length > branch.length + 1) folders.add(parts[branch.length]);
      else leaves.push(option);
    }

    return (
      <ul className="m-0 list-none space-y-1 p-0">
        {[...folders].map((name) => {
          const path = [...branch, name];
          const key = JSON.stringify(path);
          const open = !collapsed.has(key);

          return (
            <li key={key}>
              <button
                type="button"
                className={row}
                disabled={disabled}
                aria-expanded={open}
                onClick={() => setCollapsed((previous) => {
                  const next = new Set(previous);
                  if (next.has(key)) next.delete(key);
                  else next.add(key);
                  return next;
                })}
              >
                <span className="flex min-w-0 items-center gap-2">
                  <span aria-hidden="true" className={open ? "rotate-90 text-lg" : "text-lg"}>›</span>
                  {name}
                </span>
              </button>
              {open ? (
                <div className="ml-3 border-l border-gray-200 pl-2 sm:ml-5 sm:pl-3">
                  {renderLevel(path)}
                </div>
              ) : null}
            </li>
          );
        })}
        {leaves.map((option) => <li key={option.id}>{renderOption(option)}</li>)}
      </ul>
    );
  }

  return searching
    ? <div className="space-y-1">{options.map(renderOption)}</div>
    : renderLevel([]);
}
